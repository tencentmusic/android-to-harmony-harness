from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import shlex
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock
from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parent.parent
TESTS = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location(
    "migration_harness", ROOT / "scripts" / "migration_harness.py"
)
assert SPEC is not None and SPEC.loader is not None
HARNESS = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = HARNESS
SPEC.loader.exec_module(HARNESS)

from test_harness_paths import test_hvigorw_path

HVIGORW = test_hvigorw_path()


def write_test_png(path: Path, color: tuple[int, int, int] = (240, 240, 240)) -> None:
    image = Image.new("RGB", (16, 16), color)
    ImageDraw.Draw(image).rectangle((2, 2, 7, 5), fill=tuple(value // 3 for value in color))
    image.save(path, format="PNG")


def layout_spec_text(states: list[str]) -> str:
    state_rows = "\n".join(
        f"| {state_id} | Android frame | 16x16 px | channel header ROI | dynamic corner | approved |"
        for state_id in states
    )
    return f"""# UI Layout Spec

## required_states

{', '.join(states)}

## frame_metadata

Each state binds an Android timestamp, account_or_room, and theme so the
comparison uses the same business frame instead of an arbitrary screenshot.

## viewport

The deterministic test viewport is 16x16 physical pixels at density 3.0.

## geometry

The required channel header ROI covers x=0, y=0, width=16, height=8.

## masks

The bottom-right 4x4 dynamic animation is masked and never intersects a required ROI.

## element_source_map

| state | Android source | viewport | geometry | masks | review |
| --- | --- | --- | --- | --- | --- |
{state_rows}
| all | controller / EntryFragment.java | 16x16 px | channel header | dynamic corner | traced |
| all | layout / fragment_entry.xml | 16x16 px | channel header | dynamic corner | traced |
| all | renderer / EntryAdapter.java | 16x16 px | channel header | dynamic corner | traced |
| all | resources_drawable / live_background.xml | 16x16 px | background | dynamic corner | traced |
| all | resources_values / live_resources.xml | 16x16 px | colors and text | dynamic corner | traced |
"""


def prototype_html(state_id: str) -> str:
    return f"""<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>{state_id} prototype</title></head>
<body><main data-state-id="{state_id}"><section aria-label="channel header">
Approved migration prototype for deterministic visual comparison.
</section></main></body>
</html>
"""


def visual_regions_payload(states: list[str]) -> dict:
    return {
        "schema_version": 1,
        "states": {
            state_id: {
                "viewport": {"width": 16, "height": 16, "density": 3.0},
                "frame_metadata": {
                    "android_timestamp": "00:00:01",
                    "account_or_room": "test-account / room 321",
                    "theme": "dark",
                },
                "required_rois": [{
                    "id": "channel_header",
                    "component_id": "channel_header",
                    "assertion_ids": ["channel-header-pixels"],
                    "x": 0,
                    "y": 0,
                    "width": 16,
                    "height": 8,
                }],
                "masks": [{
                    "x": 12,
                    "y": 12,
                    "width": 4,
                    "height": 4,
                    "reason": "dynamic gift animation",
                }],
            }
            for state_id in states
        },
    }


def git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return result.stdout.strip()


def create_repo(root: Path, name: str) -> Path:
    repo = root / name
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "harness@example.invalid")
    git(repo, "config", "user.name", "Harness Test")
    (repo / "seed.txt").write_text(f"{name}\n", encoding="utf-8")
    git(repo, "add", "seed.txt")
    git(repo, "commit", "-q", "-m", "seed")
    return repo


class MigrationHarnessTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.android = create_repo(self.root, "android")
        self.harmony = create_repo(self.root, "harmony")
        android_sources = {
            "EntryFragment.java": "class EntryFragment {}\n",
            "fragment_entry.xml": "<FrameLayout />\n",
            "EntryAdapter.java": "class EntryAdapter {}\n",
            "live_background.xml": "<shape />\n",
            "live_resources.xml": "<resources />\n",
        }
        for name, content in android_sources.items():
            (self.android / name).write_text(content, encoding="utf-8")
        git(self.android, "add", *android_sources)
        git(self.android, "commit", "-q", "-m", "add render chain fixtures")
        (self.harmony / "entry.ets").write_text(
            """export function liveEntry(): void {}
export function isLiveCondition(): boolean { return true }
export function loadLiveData(): void {}
export class EntryViewModel {}
export function executeLiveAction(): void {}
export function renderLiveFeedback(): void {}
export function cleanupLiveRoom(): void {}
""",
            encoding="utf-8",
        )
        (self.harmony / ".gitignore").write_text("/build/\n", encoding="utf-8")
        (self.harmony / "build-profile.json5").write_text(
            "{ app: { products: [{ name: 'default' }] } }\n",
            encoding="utf-8",
        )
        (self.harmony / "hvigorfile.ts").write_text(
            "export default {}\n",
            encoding="utf-8",
        )
        git(
            self.harmony,
            "add",
            "entry.ets",
            ".gitignore",
            "build-profile.json5",
            "hvigorfile.ts",
        )
        git(self.harmony, "commit", "-q", "-m", "add target fixture")
        (self.root / "profile.md").write_text(
            "# Migration profile\nEvidence, UI approval, Hvigor build, and delivery gates.\n",
            encoding="utf-8",
        )
        self.run_dir = self.root / "case"
        self.args = argparse.Namespace(
            run_dir=str(self.run_dir),
            feature_id="feature.test",
            goal="migrate a complete behavior",
            mode="end-to-end",
            profile=str(self.root / "profile.md"),
            android_root=str(self.android),
            harmony_root=str(self.harmony),
            comparison_base=git(self.harmony, "rev-parse", "HEAD"),
            android_entry="com.example.Entry.start",
            harmony_target=str(self.harmony / "entry.ets"),
            android_project_id="kugou-live",
            bundle_name="example.fixture.app",
        )
        with contextlib.redirect_stdout(io.StringIO()):
            HARNESS.start_run(self.args)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_capabilities_exposes_versioned_public_contract(self) -> None:
        payload = HARNESS.capabilities_payload()
        self.assertEqual(payload["protocol_version"], HARNESS.HARNESS_PROTOCOL_VERSION)
        self.assertEqual(
            payload["supported_protocol_versions"],
            [HARNESS.HARNESS_PROTOCOL_VERSION],
        )
        self.assertEqual(payload["artifact_schema"]["current"], HARNESS.SCHEMA_VERSION)
        self.assertEqual(payload["artifact_schema"]["readable"], [1, 2, 3, 4])
        self.assertEqual(payload["artifact_schema"]["writable"], [3, 4])
        self.assertEqual(payload["commands"], list(HARNESS.PUBLIC_COMMANDS))
        self.assertEqual(payload["phases"], list(HARNESS.PHASES))
        self.assertEqual(payload["gate_versions"], HARNESS.GATE_VERSIONS)
        self.assertEqual(payload["integration_boundary"]["delivery_claim"], "delivery_ready")
        self.assertEqual(payload["journal"]["version"], 1)
        self.assertEqual(payload["adapter_spi"]["protocol_version"], 1)
        self.assertTrue(payload["package_set"]["bound_into_delivery_facts"])

    def test_published_schemas_are_valid_json_and_discoverable(self) -> None:
        payload = HARNESS.capabilities_payload()
        schema_paths = [
            *payload["schemas"]["artifacts"].values(),
            payload["schemas"]["adapter_descriptor"],
            payload["schemas"]["adapter_receipt"],
            payload["schemas"]["package_set"],
        ]
        for relative_path in schema_paths:
            schema = json.loads((ROOT / relative_path).read_text(encoding="utf-8"))
            self.assertEqual(
                schema["$schema"],
                "https://json-schema.org/draft/2020-12/schema",
            )

    def test_capabilities_cli_is_json_and_needs_no_run_directory(self) -> None:
        completed = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "migration_harness.py"), "capabilities"],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["name"], "android-to-harmony-feature-rollout-harness")
        self.assertEqual(payload["protocol_version"], 1)

    def exclude_harmony_change(self, path: Path, basis: str) -> None:
        traceability = self.read("traceability")
        traceability["change_scope"]["excluded_paths"].append({
            "path": str(path.resolve()),
            "basis": basis,
            "reviewer_kind": "human",
            "approval_reference": "TEST-FIXTURE-EXCLUSION",
        })
        self.write("traceability", traceability)

    def test_hometrans_adapter_capabilities_expose_real_upstream_contract(self) -> None:
        payload = HARNESS.hometrans_adapter_capabilities_payload()
        self.assertEqual(payload["upstream"]["package"], "@buaa_smat/hometrans")
        self.assertEqual(payload["driver"]["command"], "codex exec")
        self.assertEqual(payload["driver"]["authentication"], "codex login status")
        self.assertEqual(
            payload["actions"]["convert-pipeline"]["upstream_positional_order"],
            [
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
        )
        self.assertTrue(payload["receipt"]["candidate_only"])

    def test_hometrans_model_auth_never_returns_the_api_key(self) -> None:
        secret = "sk-super-secret-value"
        with mock.patch.dict(
            HARNESS.os.environ,
            {
                "HOMETRANS_MODEL_API_KEY": secret,
                "HOMETRANS_MODEL_NAME": "vision-model",
                "HOMETRANS_MODEL_BASE_URL": "https://models.example.invalid/v1",
            },
            clear=False,
        ):
            auth, sensitive = HARNESS._resolve_hometrans_model_auth(False)
        self.assertEqual(auth["status"], "ready")
        self.assertNotIn(secret, json.dumps(auth))
        self.assertEqual(sensitive, (secret,))

    def test_hometrans_request_rejects_unknown_fields(self) -> None:
        request = self.run_dir / "bad-hometrans-request.json"
        request.write_text(
            json.dumps({
                "schema_version": 1,
                "adapter": "hometrans",
                "action": "convert-pipeline",
                "inputs": {
                    "android_project_dir": str(self.android),
                    "harmony_project_dir": str(self.harmony),
                    "spec_file_path": str(self.harmony / "spec.md"),
                    "shell_command": "arbitrary command",
                },
            }),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(HARNESS.HarnessError, "Unknown HomeTrans input fields"):
            HARNESS._read_hometrans_request(request)

    def test_hometrans_invocation_uses_exact_positional_contract_without_shell(self) -> None:
        spec = self.harmony / "spec.md"
        spec.write_text("# Spec\n", encoding="utf-8")
        request = self.run_dir / "hometrans-request.json"
        request_payload = {
            "schema_version": 1,
            "adapter": "hometrans",
            "action": "convert-pipeline",
            "inputs": {
                "android_project_dir": str(self.android),
                "harmony_project_dir": str(self.harmony),
                "spec_file_path": str(spec),
                "max_rounds_review": 3,
                "max_rounds_test": 4,
                "skip_test": True,
            },
            "driver": {"kind": "codex", "timeout_seconds": 600},
        }
        request.write_text(json.dumps(request_payload), encoding="utf-8")
        output_dir = self.run_dir / "hometrans-output"
        output_dir.mkdir()
        fake_skill = self.run_dir / "installed-SKILL.md"
        fake_skill.write_text("name: hmos-convert-pipeline\n", encoding="utf-8")
        with mock.patch.object(
            HARNESS,
            "_resolve_hometrans_runtime",
            return_value=(
                Path("/fake/ht"),
                "0.1.20",
                Path("/fake/codex"),
                fake_skill,
                {"status": "ready", "method": "ChatGPT"},
            ),
        ):
            invocation = HARNESS.prepare_hometrans_invocation(
                request,
                self.read("manifest"),
                self.run_dir.resolve(),
                output_dir.resolve(),
            )
        self.assertEqual(Path(invocation.command_argv[0]), Path("/fake/codex"))
        self.assertEqual(invocation.command_argv[1], "exec")
        self.assertIn("/hmos-convert-pipeline", invocation.prompt)
        self.assertIn(" 3 4 true", invocation.prompt)
        self.assertNotIn("shell=True", invocation.prompt)

    def test_hometrans_adapter_refuses_to_mutate_before_ui_gate(self) -> None:
        args = argparse.Namespace(
            run_dir=str(self.run_dir),
            adapter="hometrans",
            request=str(self.run_dir / "missing.json"),
            receipt="receipts/hometrans.json",
            log="logs/hometrans.jsonl",
        )
        with self.assertRaisesRegex(HARNESS.HarnessError, "requires Harness phase"):
            HARNESS.run_adapter_run(args)

    def test_hometrans_adapter_persists_candidate_receipt_without_advancing_gate(self) -> None:
        self.reach_scope()
        spec = self.harmony / "spec.md"
        spec.write_text("# Spec\n", encoding="utf-8")
        output_dir = self.run_dir / "hometrans-output"
        request_path = self.run_dir / "hometrans-request.json"
        request_payload = {
            "schema_version": 1,
            "adapter": "hometrans",
            "action": "convert-pipeline",
            "inputs": {
                "android_project_dir": str(self.android),
                "harmony_project_dir": str(self.harmony),
                "spec_file_path": str(spec),
                "assets_output_path": str(output_dir),
                "skip_test": True,
            },
            "driver": {"kind": "codex", "timeout_seconds": 600},
        }
        request_path.write_text(json.dumps(request_payload), encoding="utf-8")
        fake_skill = self.run_dir / "installed-SKILL.md"
        fake_skill.write_text("name: hmos-convert-pipeline\n", encoding="utf-8")
        invocation = HARNESS.HomeTransInvocation(
            request=request_payload,
            command_argv=["fake-codex", "exec"],
            prompt="/hmos-convert-pipeline ...",
            output_dir=output_dir,
            last_message_path=output_dir / "adapter-last-message.md",
            skill_path=fake_skill,
            hometrans_version="0.1.20",
            auth={
                "codex": {"status": "ready", "method": "ChatGPT"},
                "hometrans_model": {"status": "not_required", "reason": "skip_test=true"},
            },
            sensitive_values=(),
        )
        real_subprocess_run = subprocess.run

        def execute_adapter(
            command: list[str],
            *run_args: object,
            **run_kwargs: object,
        ) -> subprocess.CompletedProcess:
            if command == ["fake-codex", "exec"]:
                (output_dir / "pipeline-manifest.md").write_text(
                    "# HomeTrans candidate manifest\n",
                    encoding="utf-8",
                )
                (self.harmony / "generated.ets").write_text(
                    "export const generated = true\n",
                    encoding="utf-8",
                )
                return subprocess.CompletedProcess(command, 0, stdout="candidate generated\n")
            return real_subprocess_run(command, *run_args, **run_kwargs)

        args = argparse.Namespace(
            run_dir=str(self.run_dir),
            adapter="hometrans",
            request=str(request_path),
            receipt="receipts/hometrans.json",
            log="logs/hometrans.jsonl",
        )
        with mock.patch.object(
            HARNESS,
            "prepare_hometrans_invocation",
            return_value=invocation,
        ), mock.patch.object(
            HARNESS.subprocess,
            "run",
            side_effect=execute_adapter,
        ), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(HARNESS.run_adapter_run(args), 0)

        receipt = json.loads(
            (self.run_dir / "receipts" / "hometrans.json").read_text(encoding="utf-8")
        )
        self.assertEqual(receipt["status"], "succeeded")
        self.assertTrue(receipt["candidate_only"])
        self.assertFalse(receipt["harness"]["phase_advanced_by_adapter"])
        self.assertEqual(receipt["harness"]["phase_before"], "ui_prototype_approved")
        self.assertEqual(receipt["harness"]["phase_after"], "ui_prototype_approved")
        self.assertIn("generated.ets", receipt["worktree"]["new_dirty_paths"])
        self.assertEqual(len(receipt["outputs"]), 1)
        registered = self.read("verification")["external_executions"]
        self.assertEqual(len(registered), 1)
        self.assertTrue(registered[0]["candidate_only"])
        self.assertEqual(registered[0]["receipt"]["sha256"], HARNESS.file_sha256(
            self.run_dir / "receipts" / "hometrans.json"
        ))

    def read(self, key: str) -> dict:
        return HARNESS.read_json(self.run_dir / HARNESS.ARTIFACTS[key])

    def implementation_adapter_args(self, capability: str) -> argparse.Namespace:
        """A deterministic local executable; it never calls a model or device."""
        adapter = self.root / "implementation-adapter.py"
        adapter.write_text(
            "#!/usr/bin/env python3\n"
            "import argparse, json\n"
            "from pathlib import Path\n"
            "p = argparse.ArgumentParser()\n"
            "p.add_argument('--harness-adapter-request', required=True)\n"
            "p.add_argument('--harness-adapter-output', required=True)\n"
            "a = p.parse_args()\n"
            "r = json.loads(Path(a.harness_adapter_request).read_text())\n"
            "Path(a.harness_adapter_output).write_text(json.dumps({\n"
            " 'adapter_protocol_version': 1, 'operation_id': r['operation_id'],\n"
            " 'run_id': r['run_id'], 'adapter_id': 'test.implementation',\n"
            " 'adapter_version': '1.0.0', 'capability': r['capability'],\n"
            " 'status': 'succeeded', 'outputs': []}))\n",
            encoding="utf-8",
        )
        adapter.chmod(0o755)
        descriptor = self.root / "implementation-adapter.json"
        HARNESS.atomic_json_write(descriptor, {
            "adapter_protocol_version": 1,
            "id": "test.implementation",
            "version": "1.0.0",
            "capabilities": [capability],
            "executable": {"path": str(adapter), "sha256": HARNESS.file_sha256(adapter)},
        })
        input_path = self.root / "implementation-input.json"
        HARNESS.atomic_json_write(input_path, {"fixture": "candidate only"})
        return argparse.Namespace(
            run_dir=str(self.run_dir), descriptor=str(descriptor),
            operation_id=f"op-{capability}", capability=capability,
            input=str(input_path),
            output=str(self.run_dir / "adapter" / f"{capability}.json"),
            log=str(self.run_dir / "adapter" / f"{capability}.log"),
        )

    def test_unified_command_contract_keeps_both_adapter_families_and_capture(self) -> None:
        payload = HARNESS.capabilities_payload()
        expected = {
            "capabilities", "adapter-capabilities", "start", "resume", "run-adapter",
            "review-ui", "run-build", "capture-screen", "compare-visual", "review-visual",
            "status", "verify", "finalize", "record-context", "record-evidence",
            "record-parity", "record-change", "record-static", "record-device",
            "record-functional", "record-package-set", "adapter-validate", "adapter-run",
            "runtime", "render-docs", "visual-preflight",
        }
        self.assertEqual(set(payload["commands"]), expected)
        self.assertEqual(payload["implementation_id"], "unified-harness-v2")
        self.assertEqual(self.read("manifest")["harness_implementation_id"], payload["implementation_id"])
        self.assertTrue(payload["adapters"]["hometrans"]["candidate_only"])
        self.assertEqual(payload["adapter_spi"]["protocol_version"], 1)
        for command in expected:
            with self.subTest(command=command), contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit) as exited:
                    HARNESS.build_parser().parse_args([command, "--help"])
                self.assertEqual(exited.exception.code, 0)

    def test_generic_mutating_adapters_require_current_ui_approval(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "scope_approved")
        for capability in ("resource-conversion", "ui-generation", "code-generation"):
            with self.subTest(capability=capability):
                args = self.implementation_adapter_args(capability)
                with self.assertRaisesRegex(HARNESS.HarnessError, "ui_prototype_approved"):
                    HARNESS.adapter_run(args)
                self.assertFalse(Path(args.output).exists())
                self.assertFalse(HARNESS.operation_events(
                    HARNESS.read_journal(self.run_dir), args.operation_id
                ))
        self.mark_ui_approved()
        args = self.implementation_adapter_args("code-generation")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(HARNESS.adapter_run(args), 0)
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "ui_prototype_approved")
        events = HARNESS.operation_events(HARNESS.read_journal(self.run_dir), args.operation_id)
        self.assertEqual([event["status"] for event in events], ["started", "committed"])

    def test_adapter_failed_exit_cannot_recover_a_claimed_success_receipt(self) -> None:
        args = self.implementation_adapter_args("android-discovery")
        descriptor = HARNESS.read_json(Path(args.descriptor))
        executable = Path(descriptor["executable"]["path"])
        executable.write_text(
            executable.read_text(encoding="utf-8")
            + "calls = Path(__file__).with_suffix('.calls')\n"
            + "calls.write_text((calls.read_text() if calls.exists() else '') + 'called\\n')\n"
            + "raise SystemExit(7)\n",
            encoding="utf-8",
        )
        descriptor["executable"]["sha256"] = HARNESS.file_sha256(executable)
        HARNESS.atomic_json_write(Path(args.descriptor), descriptor)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(HARNESS.adapter_run(args), 5)
        receipt = HARNESS.read_json(Path(args.output))
        self.assertEqual(receipt["status"], "succeeded")
        HARNESS.validate_adapter_receipt(
            receipt, HARNESS.validate_adapter_descriptor(descriptor),
            args.operation_id, args.capability, self.read("manifest"),
        )
        events = HARNESS.operation_events(HARNESS.read_journal(self.run_dir), args.operation_id)
        self.assertEqual([event["status"] for event in events], ["started", "failed"])
        self.assertEqual(events[-1]["exit_code"], 7)
        receipt_sha256 = HARNESS.file_sha256(Path(args.output))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(HARNESS.adapter_run(args), 5)
        self.assertEqual(
            HARNESS.operation_events(HARNESS.read_journal(self.run_dir), args.operation_id), events
        )
        self.assertEqual(HARNESS.file_sha256(Path(args.output)), receipt_sha256)
        self.assertEqual(executable.with_suffix(".calls").read_text(encoding="utf-8"), "called\n")

    def journaled_adapter_or_capture_args(self, command: str, suffix: str) -> argparse.Namespace:
        if command == "run-adapter":
            request_path = self.run_dir / f"hometrans-{suffix}.json"
            HARNESS.atomic_json_write(request_path, {"fixture": suffix})
            argv = [command, "--run-dir", str(self.run_dir), "--adapter", "hometrans",
                    "--request", str(request_path), "--receipt", f"receipts/{suffix}.json",
                    "--log", f"logs/{suffix}.log"]
        else:
            argv = [command, "--run-dir", str(self.run_dir), "--state-id", "live",
                    "--hdc", str(self.root / "unused-hdc"),
                    "--output", f"captures/{suffix}.png"]
        args = HARNESS.build_parser().parse_args(argv)
        self.assertIs(args.handler, HARNESS.journaled_mutation_run)
        self.assertFalse(args.operation_id)
        return args

    def test_hometrans_and_capture_cli_generate_replay_safe_operation_ids(self) -> None:
        for command in ("run-adapter", "capture-screen"):
            with self.subTest(command=command):
                args = self.journaled_adapter_or_capture_args(command, "success")
                delegate = mock.Mock(return_value=0)
                args.delegate = delegate
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(args.handler(args), 0)
                    self.assertEqual(args.handler(args), 0)
                delegate.assert_called_once_with(args)
                events = [event for event in HARNESS.read_journal(self.run_dir)
                          if event["command"] == command]
                self.assertEqual([event["status"] for event in events], ["started", "committed"])
                self.assertEqual(events[0]["operation_id"], events[1]["operation_id"])
                self.assertTrue(events[0]["operation_id"].startswith(f"auto:{command}:"))
                if command == "run-adapter":
                    HARNESS.atomic_json_write(Path(args.request), {"fixture": "changed contents"})
                    with contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(args.handler(args), 0)
                    self.assertEqual(delegate.call_count, 2)
                    latest = [event for event in HARNESS.read_journal(self.run_dir)
                              if event["command"] == command]
                    self.assertNotEqual(latest[0]["operation_id"], latest[-1]["operation_id"])

    def test_hometrans_and_capture_cli_do_not_replay_an_interrupted_execution(self) -> None:
        for command in ("run-adapter", "capture-screen"):
            with self.subTest(command=command):
                args = self.journaled_adapter_or_capture_args(command, "interrupted")
                delegate = mock.Mock(side_effect=KeyboardInterrupt("simulated process interruption"))
                args.delegate = delegate
                with self.assertRaises(KeyboardInterrupt), contextlib.redirect_stdout(io.StringIO()):
                    args.handler(args)
                with self.assertRaisesRegex(HARNESS.HarnessError, "in doubt"):
                    args.handler(args)
                delegate.assert_called_once_with(args)
                events = [event for event in HARNESS.read_journal(self.run_dir)
                          if event["command"] == command]
                self.assertEqual([event["status"] for event in events], ["started"])
                # Resolve this isolated interruption before exercising another command.
                evidence = self.run_dir / f"{command}-inspection.txt"
                evidence.write_text("SYNTHETIC: mock raised before side effects; discard this test operation.")
                resolve = HARNESS.build_parser().parse_args([
                    "runtime", "--run-dir", str(self.run_dir), "--action", "abandon-operation",
                    "--operation-id", events[-1]["operation_id"], "--reason", "Inspected synthetic interruption",
                    "--evidence", str(evidence), "--reviewed-by", "fixture-inspector"])
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(resolve.handler(resolve), 0)

    def test_generic_adapter_rejects_stale_ui_approval(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        self.mark_ui_approved()
        prototype = self.run_dir / "ui" / "prototype.html"
        prototype.write_text(prototype.read_text(encoding="utf-8") + "<!-- changed -->\n",
                             encoding="utf-8")
        args = self.implementation_adapter_args("code-generation")
        with self.assertRaisesRegex(HARNESS.HarnessError, "ui_prototype_approved"):
            HARNESS.adapter_run(args)
        self.assertFalse(Path(args.output).exists())

    def test_unified_gate_requires_local_investigation_and_behavior_interactions(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        cases = (
            ("evidence", "retrieval_contract"),
            ("parity_behavior", "android_behavior_contract_missing"),
            ("parity_interaction", "ui_state_inventory_invalid"),
        )
        for missing, code in cases:
            with self.subTest(missing=missing):
                self.mark_evidence()
                self.mark_scope()
                if missing == "evidence":
                    evidence = self.read("evidence")
                    evidence["retrieval"]["local_attempts"] = []
                    self.write("evidence", evidence)
                else:
                    parity = self.read("parity")
                    if missing == "parity_behavior":
                        parity["items"][0].pop("behavior_contract")
                    else:
                        parity["ui_scope"]["states"][0].pop("interaction_contract")
                    self.write("parity", parity)
                result = HARNESS.evaluate(str(self.run_dir))
                self.assertIn(code, {item["code"] for item in result.blockers})
                self.assertLess(HARNESS.PHASES.index(result.phase), HARNESS.PHASES.index("scope_approved"))

    def test_unified_change_scope_rejects_unmapped_and_excessive_changes(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        unexpected = self.harmony / "unmapped.ets"
        unexpected.write_text("export const unrelated = true;\n", encoding="utf-8")
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertIn("unaccounted_harmony_changes", {item["code"] for item in result.blockers})
        self.assertEqual(result.phase, "ui_prototype_approved")
        self.exclude_harmony_change(unexpected, "Synthetic unrelated file for the exclusion contract")
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "implemented")
        another = self.harmony / "second-unrelated.ets"
        another.write_text("export const another = true;\n", encoding="utf-8")
        self.exclude_harmony_change(another, "Second synthetic file for the change budget contract")
        manifest = self.read("manifest")
        manifest["execution_policy"]["max_changed_files"] = 1
        self.write("manifest", manifest)
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertIn("large_change_requires_approval", {item["code"] for item in result.blockers})
        self.assertEqual(result.phase, "ui_prototype_approved")

    def test_legacy_receipts_remain_inspectable_without_silent_approval(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        self.downgrade_to_legacy_schema()
        before = {key: self.read(key) for key in HARNESS.ARTIFACTS}
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertFalse(result.gates["delivery_ready"])
        self.assertIn("protocol_version_missing", {b["code"] for b in result.delivery_blockers})
        self.assertEqual(before, {key: self.read(key) for key in HARNESS.ARTIFACTS})
        args = self.implementation_adapter_args("code-generation")
        with self.assertRaises(HARNESS.HarnessError):
            HARNESS.adapter_run(args)
        self.assertNotIn("ui_review", self.read("parity"))

    def test_legacy_implemented_phase_cannot_authorize_hometrans(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        self.downgrade_to_legacy_schema()
        self.mark_implemented()
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "implemented")
        args = argparse.Namespace(run_dir=str(self.run_dir), adapter="hometrans",
                                  request=str(self.run_dir / "not-read-before-gate.json"),
                                  receipt="receipts/legacy.json", log="logs/legacy.log")
        with mock.patch.object(HARNESS, "prepare_hometrans_invocation") as prepare:
            with self.assertRaises(HARNESS.HarnessError):
                HARNESS.run_adapter_run(args)
            prepare.assert_not_called()
        self.assertFalse((self.run_dir / "receipts" / "legacy.json").exists())
        self.assertNotIn("ui_review", self.read("parity"))

    def test_prior_schema_v3_markers_do_not_silently_approve_new_contracts(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        manifest = self.read("manifest")
        for key in ("change_scope", "interaction_contract", "execution_discipline"):
            manifest["gate_versions"].pop(key)
        self.write("manifest", manifest)
        before = {key: self.read(key) for key in HARNESS.ARTIFACTS}
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertLessEqual(HARNESS.PHASES.index(result.phase), HARNESS.PHASES.index("scope_approved"))
        self.assertFalse(result.gates["delivery_ready"])
        self.assertEqual(before, {key: self.read(key) for key in HARNESS.ARTIFACTS})
        args = self.implementation_adapter_args("code-generation")
        with self.assertRaises(HARNESS.HarnessError):
            HARNESS.adapter_run(args)
        self.assertFalse(Path(args.output).exists())

    def test_independent_run_directories_isolate_receipts_and_operation_ids(self) -> None:
        other_run = self.root / "second-case"
        other_args = argparse.Namespace(**vars(self.args))
        other_args.run_dir = str(other_run)
        other_args.artifact_root = str(other_run)
        other_args.feature_id = "feature.second"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(HARNESS.start_run(other_args), 0)
        other_manifest = HARNESS.read_json(other_run / HARNESS.ARTIFACTS["manifest"])
        self.assertNotEqual(self.read("manifest")["run_id"], other_manifest["run_id"])
        for run_dir in (self.run_dir, other_run):
            input_path = run_dir / "evidence-input.json"
            candidate = HARNESS.read_json(run_dir / HARNESS.ARTIFACTS["evidence"])
            candidate["notes"] = str(run_dir)
            HARNESS.atomic_json_write(input_path, candidate)
            args = argparse.Namespace(command="record-evidence", run_dir=str(run_dir),
                                      operation_id="same-id-per-isolated-run", input=str(input_path))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(HARNESS.record_payload_run(args), 0)
        self.assertEqual(self.read("evidence")["notes"], str(self.run_dir))
        self.assertEqual(HARNESS.read_json(other_run / HARNESS.ARTIFACTS["evidence"])["notes"],
                         str(other_run))
        self.mark_context()
        self.assertEqual(HARNESS.read_json(other_run / HARNESS.ARTIFACTS["manifest"]), other_manifest)
        for run_dir in (self.run_dir, other_run):
            events = HARNESS.operation_events(HARNESS.read_journal(run_dir), "same-id-per-isolated-run")
            self.assertEqual([event["status"] for event in events], ["started", "committed"])

    def test_capture_screen_requires_build_and_approved_state(self) -> None:
        args = argparse.Namespace(run_dir=str(self.run_dir), state_id="unknown",
                                  hdc=str(self.root / "missing-hdc"), target=None,
                                  output="evidence/capture.png")
        with self.assertRaisesRegex(HARNESS.HarnessError, "successful Harness run-build"):
            HARNESS.capture_screen_run(args)
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        with self.assertRaisesRegex(HARNESS.HarnessError, "approved --state-id"):
            HARNESS.capture_screen_run(args)

    def test_old_runner_hash_cannot_be_promoted_to_a_current_build(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        verification = self.read("verification")
        verification["build"]["runner_receipt"]["script_sha256"] = "0" * 64
        self.write("verification", verification)
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "wired")
        self.assertFalse(result.gates["build_passed"])
        self.assertIn("build_runner_stale", {item["code"] for item in result.delivery_blockers})
        self.assertEqual(self.read("verification")["build"]["runner_receipt"]["script_sha256"],
                         "0" * 64)

    def test_capture_screen_preserves_hdc_build_and_image_provenance_offline(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        self.mark_ui_approved()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        before = self.read("verification")
        self.assertEqual(before["build"]["runner_receipt"]["script_sha256"],
                         HARNESS.file_sha256(ROOT / "scripts" / "migration_harness.py"))
        hdc = self.root / "hdc"
        hdc.write_text("#!/bin/sh\nexit 99\n", encoding="utf-8")
        hdc.chmod(0o755)
        hdc = hdc.resolve()
        output_path = self.run_dir / "evidence" / "captured-live.png"
        real_run = subprocess.run
        device_commands = []
        power_state = {"override": 10000}

        def fake_hdc(command: list[str], *args: object, **kwargs: object) -> subprocess.CompletedProcess:
            if command[0] != str(hdc):
                return real_run(command, *args, **kwargs)
            device_commands.append(command)
            if command[1:] == ["list", "targets"]:
                stdout = "OFFLINE-DEVICE\n"
            elif command[3:] == ["shell", "hidumper", "-s", "PowerManagerService", "-a", "-s"]:
                stdout = "ScreenOffTime: Timeout=600000ms OverrideTimeout=" + str(power_state["override"]) + "ms\n"
            elif command[3:] == ["shell", "power-shell", "timeout", "-o", "7200000"]:
                power_state["override"] = 7200000
                stdout = ""
            elif command[1:4] == ["-t", "OFFLINE-DEVICE", "install"]:
                stdout = "App install path success\n"
            elif command[3:7] == ["shell", "bm", "dump", "-n"]:
                stdout = json.dumps({"name": "example.fixture.app", "versionCode": 1})
            elif command[3:] == ["shell", "aa", "dump", "-a"]:
                stdout = json.dumps({"bundleName": "example.fixture.app", "state": "FOREGROUND"})
            elif command[1:] == ["-t", "OFFLINE-DEVICE", "shell", "snapshot_display"]:
                stdout = "saved /data/local/tmp/snapshot.png\n"
            elif command[1:5] == ["-t", "OFFLINE-DEVICE", "file", "recv"]:
                write_test_png(Path(command[-1]))
                stdout = "File received\n"
            else:
                raise AssertionError(f"Unexpected device command: {command}")
            return subprocess.CompletedProcess(command, 0, stdout=stdout)

        args = argparse.Namespace(run_dir=str(self.run_dir), state_id="live", hdc=str(hdc),
                                  target=None, output=str(output_path))
        with mock.patch.object(HARNESS.subprocess, "run", side_effect=fake_hdc), \
                contextlib.redirect_stdout(io.StringIO()):
            prepare_args = argparse.Namespace(**vars(args))
            prepare_args.prepare_installation = True
            prepare_args.output = str(self.run_dir / "evidence" / "installation")
            self.assertEqual(HARNESS.capture_screen_run(prepare_args), 0)
            self.assertEqual(HARNESS.capture_screen_run(args), 0)
        after = self.read("verification")
        self.assertEqual(len(device_commands), 12)
        self.assertEqual(power_state["override"], 7200000)
        self.assertLess(next(i for i, c in enumerate(device_commands) if "power-shell" in c),
                        next(i for i, c in enumerate(device_commands) if "install" in c))
        self.assertEqual(len(after["install_sessions"]), 1)
        self.assertEqual(after["install_sessions"][0]["status"], "passed")
        self.assertEqual(after["build"], before["build"])
        self.assertEqual(after["device"], before["device"])
        self.assertEqual(len(after["captures"]), 1)
        capture = after["captures"][0]
        self.assertEqual(capture["runner"], "migration_harness.capture-screen")
        self.assertEqual(capture["state_id"], "live")
        self.assertEqual(capture["target"], "OFFLINE-DEVICE")
        self.assertEqual(capture["build_artifact_sha256"], before["build"]["artifact_sha256"])
        self.assertEqual(capture["hdc"]["sha256"], HARNESS.file_sha256(hdc))
        self.assertEqual(capture["image"]["sha256"], HARNESS.file_sha256(output_path))
        self.assertEqual(capture["receipt"]["sha256"], HARNESS.file_sha256(Path(capture["receipt"]["path"])))
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "build_passed")

    def write(self, key: str, value: dict) -> None:
        HARNESS.atomic_json_write(self.run_dir / HARNESS.ARTIFACTS[key], value)

    def test_start_initializes_an_append_only_journal(self) -> None:
        events = HARNESS.read_journal(self.run_dir)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["command"], "start")
        self.assertEqual(events[0]["status"], "committed")
        self.assertEqual(events[0]["sequence"], 1)

    def test_journal_is_hash_chained_and_tampering_fails_closed(self) -> None:
        HARNESS.append_journal_event(self.run_dir, {
            "operation_id": "op-audit-001",
            "command": "record-evidence",
            "status": "started",
            "payload_sha256": "abc",
            "target": "evidence",
        })
        path = self.run_dir / HARNESS.JOURNAL_FILENAME
        lines = path.read_text(encoding="utf-8").splitlines()
        first = json.loads(lines[0])
        first["command"] = "tampered"
        lines[0] = json.dumps(first)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        with self.assertRaisesRegex(HARNESS.HarnessError, "event hash"):
            HARNESS.read_journal(self.run_dir)

    def test_record_command_is_idempotent_and_rejects_operation_reuse(self) -> None:
        evidence = self.read("evidence")
        evidence["retrieval"]["queries"] = []
        input_path = self.root / "evidence-input.json"
        HARNESS.atomic_json_write(input_path, evidence)
        args = argparse.Namespace(
            command="record-evidence",
            run_dir=str(self.run_dir),
            operation_id="op-evidence-001",
            input=str(input_path),
        )
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(HARNESS.record_payload_run(args), 0)
            self.assertEqual(HARNESS.record_payload_run(args), 0)
        events = HARNESS.operation_events(
            HARNESS.read_journal(self.run_dir), "op-evidence-001"
        )
        self.assertEqual([event["status"] for event in events], ["started", "committed"])

        evidence["retrieval"]["queries"].append({"seq": 1})
        HARNESS.atomic_json_write(input_path, evidence)
        with self.assertRaisesRegex(HARNESS.HarnessError, "different command, target, or payload"):
            HARNESS.record_payload_run(args)

    def test_existing_mutation_commands_can_use_the_same_idempotent_journal(self) -> None:
        calls: list[str] = []

        def delegate(_args: argparse.Namespace) -> int:
            calls.append("called")
            print('{"status":"not_ready"}')
            return 2

        args = argparse.Namespace(
            command="finalize",
            run_dir=str(self.run_dir),
            operation_id="op-finalize-001",
            delegate=delegate,
        )
        first = io.StringIO()
        second = io.StringIO()
        with contextlib.redirect_stdout(first):
            self.assertEqual(HARNESS.journaled_mutation_run(args), 2)
        with contextlib.redirect_stdout(second):
            self.assertEqual(HARNESS.journaled_mutation_run(args), 2)
        self.assertEqual(calls, ["called"])
        replay = json.loads(second.getvalue())
        self.assertFalse(replay["verified"])
        self.assertEqual(replay["replayed_operation_id"], "op-finalize-001")
        events = HARNESS.operation_events(
            HARNESS.read_journal(self.run_dir), "op-finalize-001"
        )
        self.assertEqual([event["status"] for event in events], ["started", "committed"])

    def test_package_set_is_recorded_and_drift_blocks_delivery(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        manifest = self.read("manifest")
        verification = self.read("verification")
        package_path = Path(verification["build"]["artifact_path"])
        package_set = {
            "schema_version": 1,
            "run_id": manifest["run_id"],
            "build_receipt_sha256": HARNESS.canonical_sha256(verification["build"]),
            "packages": [{
                "id": "entry",
                "kind": "hap",
                "role": "primary",
                "path": str(package_path),
                "sha256": verification["build"]["artifact_sha256"],
                "source_snapshot": HARNESS.repo_snapshot(
                    manifest["harmony"]["root"], manifest["artifact_root"]
                ),
            }],
        }
        fake_path = self.run_dir / "packages" / "fake.hap"
        fake_path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(fake_path, "w") as archive:
            archive.writestr("module.json", "{}")
        fake_set = json.loads(json.dumps(package_set))
        fake_set["packages"][0]["path"] = str(fake_path)
        fake_set["packages"][0]["sha256"] = HARNESS.file_sha256(fake_path)
        with self.assertRaisesRegex(HARNESS.HarnessError, "produced by run-build"):
            HARNESS.validate_package_set(fake_set, manifest, verification)
        input_path = self.root / "package-set.json"
        HARNESS.atomic_json_write(input_path, package_set)
        args = argparse.Namespace(
            command="record-package-set",
            run_dir=str(self.run_dir),
            operation_id="op-packages-001",
            input=str(input_path),
        )
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(HARNESS.record_payload_run(args), 0)
        self.assertEqual(self.read("verification")["package_set"], package_set)
        with zipfile.ZipFile(package_path, "a") as archive:
            archive.writestr("changed.txt", "drift")
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertIn(
            "package_set_invalid",
            {item["code"] for item in result.delivery_blockers},
        )

    def test_adapter_spi_executes_hash_bound_tool_and_is_idempotent(self) -> None:
        adapter = self.root / "test-adapter.py"
        adapter.write_text(
            """#!/usr/bin/env python3
import argparse, json, os, time
from pathlib import Path
if os.environ.get('HARNESS_UNDECLARED_SECRET'):
    raise SystemExit(91)
p = argparse.ArgumentParser()
p.add_argument('--harness-adapter-request', required=True)
p.add_argument('--harness-adapter-output', required=True)
a = p.parse_args()
r = json.loads(Path(a.harness_adapter_request).read_text())
if r['payload'].get('sleep_seconds'):
    time.sleep(r['payload']['sleep_seconds'])
Path(a.harness_adapter_output).write_text(json.dumps({
  'adapter_protocol_version': 1,
  'operation_id': r['operation_id'],
  'run_id': r['run_id'],
  'adapter_id': 'test.adapter',
  'adapter_version': '1.0.0',
  'capability': r['capability'],
  'status': 'succeeded',
  'outputs': []
}) + '\\n')
""",
            encoding="utf-8",
        )
        adapter.chmod(0o755)
        descriptor_path = self.root / "adapter.json"
        descriptor_value = {
            "adapter_protocol_version": 1,
            "id": "test.adapter",
            "version": "1.0.0",
            "capabilities": ["android-discovery"],
            "executable": {
                "path": str(adapter),
                "sha256": HARNESS.file_sha256(adapter),
            },
        }
        HARNESS.atomic_json_write(descriptor_path, descriptor_value)
        input_path = self.root / "adapter-input.json"
        HARNESS.atomic_json_write(input_path, {"entry": "EntryFragment"})
        args = argparse.Namespace(
            run_dir=str(self.run_dir),
            descriptor=str(descriptor_path),
            operation_id="op-adapter-001",
            capability="android-discovery",
            input=str(input_path),
            output=str(self.run_dir / "adapter" / "receipt.json"),
            log=str(self.run_dir / "adapter" / "adapter.log"),
        )
        with mock.patch.dict(
            HARNESS.os.environ,
            {"HARNESS_UNDECLARED_SECRET": "must-not-leak"},
        ):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(HARNESS.adapter_run(args), 0)
                self.assertEqual(HARNESS.adapter_run(args), 0)
        events = HARNESS.operation_events(
            HARNESS.read_journal(self.run_dir), "op-adapter-001"
        )
        self.assertEqual([event["status"] for event in events], ["started", "committed"])

        timeout_input = self.root / "adapter-timeout-input.json"
        HARNESS.atomic_json_write(timeout_input, {"sleep_seconds": 2})
        timeout_args = argparse.Namespace(**vars(args))
        timeout_args.operation_id = "op-adapter-timeout"
        timeout_args.input = str(timeout_input)
        timeout_args.output = str(self.run_dir / "adapter" / "timeout.json")
        timeout_args.log = str(self.run_dir / "adapter" / "timeout.log")
        timeout_args.timeout_seconds = 1
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(HARNESS.adapter_run(timeout_args), 5)
        timeout_events = HARNESS.operation_events(
            HARNESS.read_journal(self.run_dir), "op-adapter-timeout"
        )
        self.assertEqual([event["status"] for event in timeout_events], ["started", "failed"])
        self.assertEqual(timeout_events[-1]["reason"], "timed_out")

        operation_id = "op-adapter-in-doubt"
        in_doubt_args = argparse.Namespace(**vars(args))
        in_doubt_args.operation_id = operation_id
        in_doubt_args.output = str(self.run_dir / "adapter" / "in-doubt.json")
        in_doubt_args.log = str(self.run_dir / "adapter" / "in-doubt.log")
        manifest = self.read("manifest")
        normalized_descriptor = HARNESS.validate_adapter_descriptor(descriptor_value)
        request = {
            "adapter_protocol_version": 1,
            "operation_id": operation_id,
            "run_id": manifest["run_id"],
            "feature_id": manifest["feature_id"],
            "capability": "android-discovery",
            "payload": {"entry": "EntryFragment"},
        }
        payload_sha256 = HARNESS.canonical_sha256({
            "descriptor": normalized_descriptor,
            "request": request,
            "output": str(Path(in_doubt_args.output).resolve()),
            "log": str(Path(in_doubt_args.log).resolve()),
            "timeout_seconds": 1800,
        })
        HARNESS.append_journal_event(self.run_dir, {
            "operation_id": operation_id,
            "command": "adapter-run",
            "status": "started",
            "payload_sha256": payload_sha256,
            "target": in_doubt_args.output,
        })
        with mock.patch.object(HARNESS.subprocess, "run") as run:
            with self.assertRaisesRegex(HARNESS.HarnessError, "in doubt"):
                HARNESS.adapter_run(in_doubt_args)
            run.assert_not_called()

    def mark_context(self) -> None:
        manifest = self.read("manifest")
        android = manifest["code_intelligence"]["android"]
        android["status"] = "available"
        android["status_checked_at"] = "2026-08-24T00:00:00+00:00"
        self.write("manifest", manifest)

    def mark_evidence(self, *, local_confirmation: bool = True) -> None:
        evidence = self.read("evidence")
        evidence["retrieval"]["local_attempts"] = [{
            "id": "LOCAL-001",
            "tool": "rg",
            "question": "Locate the Android entry and direct callers in the checked-out source",
            "result": "The local search found the entry but needs graph expansion for indirect callers",
        }]
        evidence["retrieval"]["queries"] = [
            {
                "seq": 1,
                "tool": "kb_codegraph_status",
                "project_id": "kugou-live",
                "module_rel": None,
                "query": "",
                "limit": 20,
                "truncated": False,
                "accepted": False,
            },
            {
                "seq": 2,
                "tool": "kb_codegraph_search",
                "project_id": "kugou-live",
                "module_rel": "fanxingallinone/FABusiness",
                "query": "Entry.start",
                "limit": 20,
                "truncated": False,
                "accepted": True,
                "reason": "Local search cannot enumerate indirect cross-module callers reliably",
                "local_attempt_ids": ["LOCAL-001"],
            },
            {
                "seq": 3,
                "tool": "kb_source_read",
                "project_id": "kugou-live",
                "module_rel": "fanxingallinone/FABusiness",
                "query": "Entry.java",
                "limit": 20,
                "truncated": False,
                "accepted": True,
                "reason": "Read the graph-selected source, then confirm critical claims locally",
                "local_attempt_ids": ["LOCAL-001"],
            },
        ]
        controller = self.android / "EntryFragment.java"
        sources = [{"type": "codegraph", "locator": "Entry.start"}]
        if local_confirmation:
            sources.append({
                "type": "android_source",
                "locator": "EntryFragment.java:1",
                "path": str(controller.resolve()),
                "sha256": HARNESS.file_sha256(controller),
            })
        render_chain = {
            "E-CONTROLLER": "EntryFragment.java",
            "E-LAYOUT": "fragment_entry.xml",
            "E-RENDERER": "EntryAdapter.java",
            "E-DRAWABLE": "live_background.xml",
            "E-VALUES": "live_resources.xml",
        }
        evidence["items"] = [{
            "id": "E-001",
            "claim": "The entry reaches the target behavior",
            "confidence": "confirmed",
            "critical": True,
            "direct": True,
            "sources": sources,
        }]
        evidence["items"].extend({
            "id": evidence_id,
            "claim": f"Android render-chain source is {filename}",
            "confidence": "confirmed",
            "critical": False,
            "direct": True,
            "sources": [{
                "type": "android_source",
                "locator": f"{filename}:1",
                "path": str((self.android / filename).resolve()),
                "sha256": HARNESS.file_sha256(self.android / filename),
            }],
        } for evidence_id, filename in render_chain.items())
        frame_path = self.run_dir / "evidence" / "android-live-frame.png"
        frame_path.parent.mkdir(parents=True, exist_ok=True)
        write_test_png(frame_path)
        evidence["items"].append({
            "id": "E-FRAME-LIVE",
            "claim": "Android recording frame defines the canonical live UI state",
            "confidence": "confirmed",
            "critical": False,
            "direct": True,
            "sources": [{
                "type": "recording_frame",
                "locator": "recording.mp4@00:00:01",
                "path": str(frame_path.resolve()),
                "sha256": HARNESS.file_sha256(frame_path),
                "state_id": "live",
                "timestamp": "00:00:01",
            }],
        })
        all_evidence_ids = ["E-001", *render_chain, "E-FRAME-LIVE"]
        for coverage in evidence["coverage"]:
            coverage["status"] = "complete"
            coverage["evidence_ids"] = all_evidence_ids
        evidence["review_package"] = {
            **HARNESS.contract("review").template(),
            "id": "TEST-DISCOVERY", "status": "ready",
            "android_snapshot": self.read("manifest")["android"],
            "input_refs": [{"kind": "user_input", "reference": "fixture-task/user-1"}],
            "evidence_ids": all_evidence_ids,
        }
        self.write("evidence", evidence)

    def mark_scope(self, *, strategy: str = "equivalent") -> None:
        parity = self.read("parity")
        parity["scope_approval"] = {
            "status": "approved",
            "basis": "User approved the recovered scope",
            "approved_at": "2026-08-24T00:00:00+00:00",
        }
        parity["ui_scope"] = {
            "status": "required",
            "basis": "Android recording and render-chain evidence define the live state",
            "states": [{
                "id": "live",
                "android_timestamp": "00:00:01",
                "account_or_room": "test-account / room 321",
                "theme": "dark",
                "evidence_ids": [
                    "E-CONTROLLER",
                    "E-LAYOUT",
                    "E-RENDERER",
                    "E-DRAWABLE",
                    "E-VALUES",
                    "E-FRAME-LIVE",
                ],
                "acceptance_ids": ["A-001"],
                "required_roi_ids": ["channel_header"],
                "components": [{
                    "id": "channel_header", "critical": True,
                    "bounds": {"x": 0, "y": 0, "width": 16, "height": 8},
                    "source_locator": "EntryAdapter.java#bindHeader",
                    "assertions": [{"id": "channel-header-pixels", "kind": "pixel_match"}],
                }],
                "interaction_contract": {
                    "surface_kind": "page",
                    "content_tap": "Content taps execute only their bound action",
                    "outside_tap": "Not applicable for a full-page surface",
                    "back_or_escape": "Back exits through the Android-equivalent lifecycle path",
                    "primary_actions": ["Open and complete the feature"],
                },
            }],
        }
        parity["items"] = [{
            "id": "P-001",
            "behavior": "Open and complete the feature",
            "android_behavior": "Entry to final action",
            "harmony_current": "Missing",
            "strategy": strategy,
            "evidence_ids": ["E-001"],
            "acceptance_ids": ["A-001"],
            "behavior_contract": {
                "preconditions": ["The entry is visible and the feature policy allows access"],
                "inputs": ["The user taps the feature entry"],
                "state_transitions": ["idle -> loading -> success or error"],
                "side_effects": ["The target action is issued exactly once"],
                "failure_and_retry": ["Failure remains visible and retry starts a new request generation"],
                "exit_and_reentry": ["Exit cancels stale work and re-entry reloads current data"],
            },
        }]
        fixture = self.evidence_file("scenario-fixture.json", json.dumps({
            "schema_version": 1, "record_type": "harness_fixture", "fixture_id": "F-LIVE",
            "status": "ready", "data": {"action_count": 1},
        }))
        parity["scenarios"] = [{
            "id": "S-LIVE", "parity_ids": ["P-001"], "acceptance_ids": ["A-001"],
            "source_evidence_ids": ["E-001"], "preconditions": ["Entry visible and allowed"],
            "actions": [{"id": "ACT-OPEN", "kind": "tap", "target": "feature-entry"}],
            "assertions": [{"id": "ASSERT-ACTION", "action_id": "ACT-OPEN", "type": "equals",
                            "observation_kind": "consumer_event", "selector": "action_count", "expected": 1}],
            "required_execution_kind": "device_observed",
            "fixture": {"id": "F-LIVE", "status": "ready", "artifact": fixture},
            "source_files": [self.harmony_locator_record("liveEntry")],
        }]
        if strategy == "defer":
            parity["scenarios"] = []
        self.write("parity", parity)
        self.approve_scope_fixture()

    def approve_scope_fixture(self) -> None:
        """Explicit synthetic human decision, used only while arranging test scope."""
        evidence, parity, manifest = self.read("evidence"), self.read("parity"), self.read("manifest")
        api = HARNESS.contract("review")
        evidence["review_package"]["evidence_ids"] = [item["id"] for item in evidence["items"]]
        digest = api.package_digest(evidence, parity, manifest)
        presented = self.evidence_file("scope-package.md", api.render_review_package(evidence, parity, manifest))
        evidence["review_package"]["presentation"] = {
            "thread_reference": "fixture-task/assistant-2", "presented_at": "2026-09-06T01:00:00Z",
            "package_sha256": digest, "artifact": presented,
        }
        parity["scope_approval"] = {
            "status": "approved", "decision_scope": "scope", "reviewer_kind": "human",
            "reviewer": "Fixture Human", "basis": "Offline test fixture explicitly approves this scope",
            "approval_reference": "fixture-task/user-3", "approved_at": "2026-09-06T01:00:01Z",
            "review_package_id": evidence["review_package"]["id"], "review_package_sha256": digest,
            "presented_artifact": presented,
            "approval_evidence": self.evidence_file("scope-decision.txt", "TEST FIXTURE: approve this scope"),
        }
        self.write("evidence", evidence)
        self.write("parity", parity)

    def record_ui_review(
        self,
        decision: str,
        *,
        layout_spec: str | None = None,
        prototypes: list[str] | None = None,
        prototype_renders: list[str] | None = None,
        visual_regions: str | None = None,
        baselines: list[str] | None = None,
        android_sources: list[str] | None = None,
        android_source_evidence: list[str] | None = None,
        reviewer: str = "Human Reviewer",
        basis: str = "Explicit review decision for the test fixture",
    ) -> None:
        sequence = getattr(self, "_ui_approval_sequence", 0) + 1
        self._ui_approval_sequence = sequence
        approval_dir = self.run_dir / "approvals"
        approval_dir.mkdir(parents=True, exist_ok=True)
        approval_evidence = approval_dir / f"ui-approval-{sequence}.txt"
        approval_evidence.write_text(
            f"Human UI decision: {decision}\nBasis: {basis}\n",
            encoding="utf-8",
        )
        prototype_values = prototypes or []
        render_values = prototype_renders or []
        regions_path = visual_regions
        if decision == "approved":
            state_ids = [
                value.split("=", 1)[0].strip()
                for value in prototype_values
                if "=" in value and value.split("=", 1)[0].strip()
            ]
            ui_root = self.run_dir / "ui"
            ui_root.mkdir(parents=True, exist_ok=True)
            if not render_values:
                for state_id in state_ids:
                    render_path = ui_root / f"prototype-render-{state_id}-{sequence}.png"
                    write_test_png(render_path)
                    render_values.append(f"{state_id}={render_path}")
            if regions_path is None:
                generated_regions = ui_root / f"visual-regions-{sequence}.json"
                generated_regions.write_text(
                    json.dumps(visual_regions_payload(state_ids), ensure_ascii=False, indent=2)
                    + "\n",
                    encoding="utf-8",
                )
                regions_path = str(generated_regions)
        args = argparse.Namespace(
            run_dir=str(self.run_dir),
            decision=decision,
            reviewer=reviewer,
            basis=basis,
            approval_reference=f"USER-UI-APPROVAL-{sequence}",
            approval_evidence=str(approval_evidence),
            layout_spec=layout_spec,
            prototype=prototype_values,
            prototype_render=render_values,
            visual_regions=regions_path,
            baseline=baselines or [],
            android_source=android_sources or [],
            android_source_evidence=android_source_evidence or [],
        )
        with contextlib.redirect_stdout(io.StringIO()):
            HARNESS.review_ui_run(args)

    def mark_ui_not_applicable(self) -> None:
        parity = self.read("parity")
        parity["ui_scope"] = {
            "status": "not_applicable",
            "basis": "The fixture exercises no user-visible UI behavior",
            "states": [],
        }
        self.write("parity", parity)
        self.approve_scope_fixture()
        self.record_ui_review(
            "not_applicable",
            basis="The test fixture has no user-visible UI",
        )

    def mark_ui_approved(self) -> tuple[Path, Path, Path]:
        ui_root = self.run_dir / "ui"
        ui_root.mkdir(parents=True, exist_ok=True)
        layout_spec = ui_root / "LAYOUT_SPEC.md"
        prototype = ui_root / "prototype.html"
        baseline = ui_root / "android-baseline.png"
        layout_spec.write_text(layout_spec_text(["live"]), encoding="utf-8")
        prototype.write_text(prototype_html("live"), encoding="utf-8")
        write_test_png(baseline)
        self.record_ui_review(
            "approved",
            layout_spec=str(layout_spec),
            prototypes=[f"live={prototype}"],
            baselines=[f"live={baseline}"],
            android_sources=[
                "controller=EntryFragment.java:1",
                "layout=fragment_entry.xml",
                "renderer=EntryAdapter.java:1",
                "resources_drawable=live_background.xml",
                "resources_values=live_resources.xml",
            ],
            android_source_evidence=[
                "controller=E-CONTROLLER",
                "layout=E-LAYOUT",
                "renderer=E-RENDERER",
                "resources_drawable=E-DRAWABLE",
                "resources_values=E-VALUES",
            ],
            basis="The human reviewer approved this exact layout and prototype",
        )
        return layout_spec, prototype, baseline

    def downgrade_to_legacy_schema(self) -> None:
        for key in HARNESS.ARTIFACTS:
            artifact = self.read(key)
            artifact["schema_version"] = 1
            self.write(key, artifact)
        manifest = self.read("manifest")
        manifest.pop("harness_protocol_version", None)
        manifest.pop("gate_versions", None)
        self.write("manifest", manifest)
        parity = self.read("parity")
        parity.pop("ui_review", None)
        self.write("parity", parity)

    def harmony_locator_record(self, symbol: str) -> dict:
        path = (self.harmony / "entry.ets").resolve()
        return {
            "path": str(path),
            "sha256": HARNESS.file_sha256(path),
            "locator": f"entry.ets#{symbol}",
        }

    def mark_implemented(self) -> None:
        traceability = self.read("traceability")
        traceability["changes"] = [{
            "id": "CH-001",
            "parity_ids": ["P-001"],
            "files": [{
                **self.harmony_locator_record("EntryViewModel"),
                "kind": "preexisting_reuse",
                "basis": "The committed target fixture is the existing integration seam",
            }],
            "status": "implemented",
        }]
        self.write("traceability", traceability)

    def mark_wired(self) -> None:
        traceability = self.read("traceability")
        traceability["reachability"] = [{
            "parity_id": "P-001",
            "status": "passed",
            "entry": "button click",
            "condition": "feature policy",
            "data_or_message": "repository request",
            "coordinator": "view model",
            "final_action": "target action",
            "feedback": "success and error state",
            "cleanup": "cancel on disappear",
            "proof": {
                "entry": self.harmony_locator_record("liveEntry"),
                "condition": self.harmony_locator_record("isLiveCondition"),
                "data_or_message": self.harmony_locator_record("loadLiveData"),
                "coordinator": self.harmony_locator_record("EntryViewModel"),
                "final_action": self.harmony_locator_record("executeLiveAction"),
                "feedback": self.harmony_locator_record("renderLiveFeedback"),
                "cleanup": self.harmony_locator_record("cleanupLiveRoom"),
            },
        }]
        traceability["skeleton_audit"]["status"] = "passed"
        self.write("traceability", traceability)

    def mark_static(self) -> None:
        verification = self.read("verification")
        verification["static"] = {
            "status": "passed",
            "checks": [
                "reachability",
                "negative conclusions",
                "ui interaction boundaries",
            ],
            "evidence": self.evidence_file(
                "static-audit.txt",
                "Reachability passed. No zero callers, zero consumers, or write-only fields.\n",
            ),
            "source_snapshot": self.current_harmony_snapshot(),
        }
        self.write("verification", verification)

    def mark_build(self) -> None:
        build_artifact = self.run_dir / "artifacts" / "entry.hap"
        build_artifact.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(build_artifact, "w") as package:
            package.writestr("module.json", json.dumps({"app": {"bundleName": self.read("manifest")["application"]["bundle_name"]}, "module": {"name": "entry"}}))
        build_log = self.run_dir / "evidence" / "hvigor-build.log"
        build_log.parent.mkdir(parents=True, exist_ok=True)
        build_log.write_text("BUILD SUCCESSFUL\n", encoding="utf-8")
        build_log_record = {
            "path": str(build_log.resolve()),
            "sha256": HARNESS.file_sha256(build_log),
        }
        build_artifact_record = {
            "path": str(build_artifact.resolve()),
            "sha256": HARNESS.file_sha256(build_artifact),
        }
        command_argv = [
            HVIGORW,
            "assembleHap",
            "--mode",
            "module",
            "-p",
            "product=default",
            "-p",
            "buildMode=debug",
        ]
        self.mark_static()
        verification = self.read("verification")
        verification["build"] = {
            "status": "passed",
            "command": shlex.join(command_argv),
            "command_argv": command_argv,
            "exit_code": 0,
            "evidence": build_log_record,
            "source_snapshot": self.current_harmony_snapshot(),
            "artifact_path": build_artifact_record["path"],
            "artifact_sha256": build_artifact_record["sha256"],
            "runner_receipt": {
                "runner": "migration_harness.run-build",
                "runner_version": 2,
                "source_guard": {"version": 1, "unchanged": True,
                                 "source_before": self.current_harmony_snapshot(),
                                 "source_after": self.current_harmony_snapshot()},
                "process": {"status": "exited", "exit_code": 0, "log_sha256": build_log_record["sha256"]},
                "script_sha256": HARNESS.file_sha256(
                    Path(HARNESS.__file__).resolve()
                ),
                "engine_files": HARNESS.engine_fingerprint(),
                "cwd": str(self.harmony.resolve()),
                "executed_at": "2026-08-26T09:00:00+00:00",
                "tool_files": [HARNESS.trusted_tool_record(Path(HVIGORW))],
                "artifact_regenerated": True,
                "log": build_log_record,
                "artifact": build_artifact_record,
            },
        }
        self.write("verification", verification)

    def current_harmony_snapshot(self) -> dict:
        manifest = self.read("manifest")
        return HARNESS.repo_snapshot(
            str(self.harmony),
            manifest.get("artifact_root", str(self.run_dir)),
        )

    def evidence_file(self, name: str, content: str = "evidence") -> dict:
        path = self.run_dir / "evidence" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return {"path": str(path), "sha256": HARNESS.file_sha256(path)}

    def typed_execution_fixture(self) -> dict:
        """Synthetic raw records for validators, not a claim of real device execution."""
        manifest, verification = self.read("manifest"), self.read("verification")
        scenario = self.read("parity")["scenarios"][0]
        executor = self.root / "fixture-observer"
        executor.write_text("#!/bin/sh\n# Offline test identity only\nexit 0\n", encoding="utf-8")
        executor.chmod(0o755)
        observation = self.evidence_file("observed-action.json", json.dumps({
            "schema_version": 1, "record_type": "harness_action_observation",
            "session_id": "SESSION-LIVE", "scenario_id": "S-LIVE", "action_id": "ACT-OPEN",
            "kind": "consumer_event", "observed_at": "2026-09-06T02:00:01Z",
            "data": {"action_count": 1}, "target": "device-test",
            "foreground_bundle": manifest["application"]["bundle_name"],
        }))
        return self.evidence_file("executed-action.json", json.dumps({
            "schema_version": 1, "record_type": "harness_execution", "run_id": manifest["run_id"],
            "scenario_id": "S-LIVE", "case_ids": ["D-001", "A-001"], "acceptance_ids": ["A-001"],
            "status": "passed", "execution_kind": "device_observed",
            "source_snapshot": self.current_harmony_snapshot(),
            "hap_sha256": verification["build"]["artifact_sha256"],
            "fixture": {"id": "F-LIVE", "sha256": scenario["fixture"]["artifact"]["sha256"]},
            "session": {"id": "SESSION-LIVE", "executor": {"path": str(executor.resolve()), "sha256": HARNESS.file_sha256(executor)},
                        "argv": [str(executor.resolve()), "--synthetic-fixture"], "cwd": str(self.harmony.resolve()),
                        "exit_code": 0, "started_at": "2026-09-06T02:00:00Z", "finished_at": "2026-09-06T02:00:02Z"},
            "device": {"target": "device-test", "bundle_name": manifest["application"]["bundle_name"],
                       "foreground_bundle": manifest["application"]["bundle_name"]},
            "actions": [{"id": "ACT-OPEN", "target": "feature-entry", "status": "completed", "evidence": [observation]}],
            "assertions": [{"id": "ASSERT-ACTION", "observation": observation}],
        }))

    def independent_review_fixture(self) -> None:
        manifest, verification = self.read("manifest"), self.read("verification")
        case = verification["functional"]["cases"][0]
        report = self.evidence_file("independent-review.json", json.dumps({
            "schema_version": 1, "record_type": "independent_review", "run_id": manifest["run_id"],
            "source_snapshot": self.current_harmony_snapshot(), "reviewed_at": "2026-09-06T02:01:00Z",
            "implementer_id": "fixture-implementer", "reviewer_id": "fixture-reviewer",
            "case_ids": ["A-001"], "assertion_ids": ["ASSERT-ACTION"],
            "case_evidence": [{"case_id": "A-001", "scenario_id": "S-LIVE",
                               "execution_sha256": case["execution"]["sha256"],
                               "assertion_ids": ["ASSERT-ACTION"], "decision": "passed"}], "findings": [],
        }))
        verification["independent_review"] = {"status": "passed", "report": report}
        self.write("verification", verification)

    def register_capture_fixture(self, output: Path, state_id: str = "live", *, color=(240, 240, 240)) -> dict:
        """Run actual receipt producers against a mocked hdc process, never a device."""
        manifest, verification = self.read("manifest"), self.read("verification")
        build = verification["build"]
        hdc = self.root / "hdc"
        hdc.write_text("#!/bin/sh\nexit 99\n", encoding="utf-8")
        hdc.chmod(0o755)
        hdc = hdc.resolve()
        real_run = subprocess.run
        bundle = manifest["application"]["bundle_name"]

        def fake_hdc(argv, *args, **kwargs):
            if argv[0] != str(hdc):
                return real_run(argv, *args, **kwargs)
            if argv[1:] == ["list", "targets"]:
                text = "device-test\n"
            elif argv[3] == "install":
                text = "App install path success\n"
            elif argv[3:7] == ["shell", "bm", "dump", "-n"]:
                text = json.dumps({"name": bundle, "versionCode": 1})
            elif argv[3:] == ["shell", "aa", "dump", "-a"]:
                text = json.dumps({"bundleName": bundle, "state": "FOREGROUND"})
            elif argv[3:] == ["shell", "snapshot_display"]:
                text = "capture saved to /data/local/tmp/test-frame.png\n"
            elif argv[3:5] == ["file", "recv"]:
                write_test_png(Path(argv[-1]), color)
                text = "File recv finish\n"
            else:
                self.fail(f"Unexpected offline device command: {argv}")
            return subprocess.CompletedProcess(argv, 0, stdout=text)

        sequence = getattr(self, "_capture_fixture_sequence", 0) + 1
        self._capture_fixture_sequence = sequence
        api = HARNESS.contract("visual_provenance")
        with mock.patch.object(subprocess, "run", side_effect=fake_hdc):
            install = api.install_session(hdc, "device-test", [{"path": build["artifact_path"], "sha256": build["artifact_sha256"]}],
                                          bundle, self.run_dir / "evidence" / f"install-{sequence}",
                                          source_snapshot=self.current_harmony_snapshot(), build_artifact_sha256=build["artifact_sha256"])
            capture = api.capture_session(hdc, "device-test", state_id, install, output,
                                          source_snapshot=self.current_harmony_snapshot(), build_artifact_sha256=build["artifact_sha256"])
        verification.setdefault("install_sessions", []).append(install)
        verification.setdefault("captures", []).append(capture)
        self.write("verification", verification)
        return capture

    def mark_device(self, status: str = "passed") -> None:
        verification = self.read("verification")
        build = verification["build"]
        cases = [{
            "id": "D-001",
            "scenario_id": "S-LIVE", "execution_kind": "device_observed",
            "status": "not_run" if status == "blocked_no_device" else "passed",
            "account_or_room": "test-account / room 321",
            "acceptance_ids": ["A-001"],
            **({
                "evidence_requirements": [
                    "installation result and launch screen recording",
                    "room 321 interaction screenshots and device logs",
                ],
            } if status == "blocked_no_device" else {
                "evidence": [self.evidence_file("device-smoke.txt")],
                "execution": self.typed_execution_fixture(),
            }),
        }]
        verification["device"] = {
            "status": status,
            "source_snapshot": self.current_harmony_snapshot(),
            "environment": {
                "device_model": (
                    "planned physical HarmonyOS device"
                    if status == "blocked_no_device" else "Test Device"
                ),
                "os_version": (
                    "planned HarmonyOS NEXT version"
                    if status == "blocked_no_device" else "HarmonyOS NEXT"
                ),
                "hap_sha256": build.get("artifact_sha256", ""),
                "account": "planned test-account" if status == "blocked_no_device" else "test-account",
                "room": "planned room 321" if status == "blocked_no_device" else "321",
                "tested_at": (
                    "planned after device becomes available"
                    if status == "blocked_no_device"
                    else "2026-08-26T10:00:00+00:00"
                ),
            },
            "cases": cases if status in {"passed", "blocked_no_device"} else [],
        }
        self.write("verification", verification)

    def mark_functional(self, status: str = "passed") -> None:
        verification = self.read("verification")
        verification["functional"] = {
            "status": status,
            "source_snapshot": self.current_harmony_snapshot(),
            "hap_sha256": verification["build"].get("artifact_sha256", ""),
            "device_environment_sha256": HARNESS.canonical_sha256(
                verification["device"].get("environment", {})
            ),
            "cases": [] if status != "passed" else [{
                "id": "A-001",
                "scenario_id": "S-LIVE", "execution_kind": "device_observed",
                "execution": self.typed_execution_fixture(),
                "status": "passed",
                "device_case_id": "D-001",
                "evidence": [self.evidence_file("functional-A-001.txt")],
            }],
        }
        self.write("verification", verification)
        if status == "passed":
            self.independent_review_fixture()

    def mark_visual(
        self,
        decision: str = "approved",
        *,
        score: float = 0.9,
        state_id: str = "live",
    ) -> None:
        sequence = getattr(self, "_visual_review_sequence", 0) + 1
        self._visual_review_sequence = sequence
        capture = self.run_dir / "evidence" / f"harmony-{state_id}.png"
        report = self.run_dir / "evidence" / f"visual-{state_id}-{sequence}.json"
        approval_evidence = (
            self.run_dir / "approvals" / f"visual-approval-{state_id}-{sequence}.txt"
        )
        capture.parent.mkdir(parents=True, exist_ok=True)
        approval_evidence.parent.mkdir(parents=True, exist_ok=True)
        self.register_capture_fixture(capture, state_id, color=(240, 240, 240) if score >= 0.8 else (0, 0, 0))
        approval_evidence.write_text(
            f"Human visual decision: {decision}\nState: {state_id}\n",
            encoding="utf-8",
        )
        compare_args = argparse.Namespace(
            run_dir=str(self.run_dir),
            state_id=state_id,
            harmony_capture=str(capture),
            comparison_report=str(report),
        )
        with contextlib.redirect_stdout(io.StringIO()):
            HARNESS.compare_visual_run(compare_args)
        review_args = argparse.Namespace(
            run_dir=str(self.run_dir),
            state_id=state_id,
            decision=decision,
            reviewer="Human Reviewer",
            basis="Compared Android, approved prototype, and Harmony device capture",
            approval_reference=f"USER-VISUAL-APPROVAL-{state_id}-{sequence}",
            approval_evidence=str(approval_evidence),
            comparison_report=str(report),
        )
        with contextlib.redirect_stdout(io.StringIO()):
            HARNESS.review_visual_run(review_args)

    def finalize(self) -> int:
        manifest = self.read("manifest")
        parity = self.read("parity")
        traceability = self.read("traceability")
        verification = self.read("verification")
        gate_lines = "".join(
            f"{gate}: {verification[gate]['status']}\n"
            for gate in ("build", "device", "visual", "functional")
        )
        parity_lines = "".join(
            f"{item['id']}: {item['strategy']}\n"
            for item in parity.get("items", [])
        )
        requirement_ids = sorted({
            value
            for item in parity.get("items", [])
            for value in [item.get("id"), *item.get("acceptance_ids", [])]
            if value
        })
        change_lines = "".join(
            f"{change.get('id')}\n"
            + "".join(
                f"{record.get('path')}\n{record.get('locator')}\n"
                if isinstance(record, dict) else f"{record}\n"
                for record in change.get("files", [])
            )
            for change in traceability.get("changes", [])
        )
        acceptance_cases = {}
        for case in verification.get("functional", {}).get("cases", []):
            for acceptance_id in HARNESS.case_acceptance_ids(case):
                acceptance_cases.setdefault(acceptance_id, []).append(case.get("status", "not_run"))
        functional_statuses = {
            acceptance_id: "passed" if all(status == "passed" for status in statuses)
            else next(status for status in statuses if status != "passed")
            for acceptance_id, statuses in acceptance_cases.items()
        }
        acceptance_lines = "".join(
            f"{acceptance_id}: {functional_statuses.get(acceptance_id, 'not_run')}\n"
            for acceptance_id in sorted({
                acceptance_id
                for item in parity.get("items", [])
                for acceptance_id in item.get("acceptance_ids", [])
            })
        )
        evidence_values = {
            f"Build artifact SHA-256: {verification.get('build', {}).get('artifact_sha256', '')}"
        }
        build_log = verification.get("build", {}).get("evidence")
        if isinstance(build_log, dict) and build_log.get("path"):
            evidence_values.add(str(build_log["path"]))
        for case in verification.get("device", {}).get("cases", []):
            if case.get("id"):
                evidence_values.add(str(case["id"]))
            evidence_values.update(
                str(record["path"])
                for record in case.get("evidence", [])
                if isinstance(record, dict) and record.get("path")
            )
        for case in verification.get("functional", {}).get("cases", []):
            evidence_values.update(
                str(record["path"])
                for record in case.get("evidence", [])
                if isinstance(record, dict) and record.get("path")
            )
        for state in verification.get("visual", {}).get("states", []):
            if state.get("id"):
                evidence_values.add(str(state["id"]))
            for record in (
                state.get("harmony_device_capture"),
                state.get("automatic_check", {}).get("evidence"),
            ):
                if isinstance(record, dict) and record.get("path"):
                    evidence_values.add(str(record["path"]))
        acceptance_evidence = "\n".join(sorted(evidence_values)) + "\n"
        documents = {
            "scope": (
                "迁移范围.md",
                "# 迁移范围\nFeature ID: feature.test\n"
                f"Android 入口: {manifest['android_entry']}\n"
                f"Harmony 目标: {manifest['harmony_target']}\n"
                + parity_lines
                + "## 边界与策略\n本范围覆盖入口、核心业务行为、异常反馈、资源与回流接线，"
                "并以证据台账和获批的 parity strategy 为唯一迁移边界。范围外能力明确保持不变，"
                "所有实现、构建、设备与验收记录均绑定当前 Harmony 源码快照，避免将旁路代码误报为交付。\n",
            ),
            "requirements": (
                "鸿蒙迁移需求说明.md",
                "# 鸿蒙迁移需求说明\nFeature ID: feature.test\n"
                + "\n".join(requirement_ids)
                + "\n## 行为与验收\n每个 parity 项必须从真实入口可达，覆盖成功、失败、空态和生命周期清理。"
                "每个 acceptance id 都必须绑定设备用例与功能证据；UI 能力还必须使用 Android 基线、"
                "获批原型与 Harmony 实机截图完成逐状态对比，任何未执行项均保留 not_run，不能视为通过。\n",
            ),
            "technical_plan": (
                "鸿蒙技术方案.md",
                "# 鸿蒙技术方案\nFeature ID: feature.test\n## 可行性\n"
                "Model 保存领域数据，ViewModel 编排状态与接口调用，View/Page 只负责 ArkUI 展示与事件转发。"
                "接口、资源、路由、回流和构建均使用目标项目现有能力，避免创建不可达骨架。"
                "异常分支通过统一状态反馈，页面消失时执行清理，并由真实 Hvigor 命令验证编译产物。\n"
                "## 变更位置\nC-001\n"
                + change_lines,
            ),
            "acceptance_report": (
                "迁移验收用例.md",
                "# 迁移验收用例\nFeature ID: feature.test\n## 执行结果\n"
                + gate_lines
                + acceptance_lines
                + acceptance_evidence
                + "## 判定说明\n本报告逐项记录构建、设备、视觉与功能 gate 的真实状态，并列出产物哈希、"
                "设备用例、截图、自动比较报告和功能证据的精确路径。build passed 不代表设备验证，"
                "blocked_no_device、failed 与 not_run 均保持原状态，只有所有必需证据新鲜且一致时才可交付。\n",
            ),
        }
        paths = {}
        for role, (name, content) in documents.items():
            path = self.run_dir / name
            path.write_text(content, encoding="utf-8")
            paths[role] = str(path)
        args = argparse.Namespace(
            run_dir=str(self.run_dir),
            prepared_by="Migration Agent",
            basis="Four documents refreshed after all validation receipts",
            scope=paths["scope"],
            requirements=paths["requirements"],
            technical_plan=paths["technical_plan"],
            acceptance_report=paths["acceptance_report"],
        )
        with contextlib.redirect_stdout(io.StringIO()):
            return HARNESS.finalize_run(args)

    def reach_scope(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        self.mark_ui_not_applicable()

    def test_start_creates_all_artifacts_and_is_not_overwritable(self) -> None:
        self.assertTrue(all((self.run_dir / name).is_file() for name in HARNESS.ARTIFACTS.values()))
        self.assertTrue(all(self.read(key)["schema_version"] == 3 for key in HARNESS.ARTIFACTS))
        self.assertEqual(
            self.read("manifest")["harness_protocol_version"],
            HARNESS.HARNESS_PROTOCOL_VERSION,
        )
        self.assertEqual(self.read("manifest")["gate_versions"]["ui_review"], 2)
        self.assertEqual(self.read("manifest")["gate_versions"]["post_implementation_visual"], 1)
        self.assertEqual(self.read("manifest")["gate_versions"]["delivery"], 1)
        self.assertEqual(self.read("parity")["ui_review"]["status"], "pending")
        with self.assertRaises(HARNESS.HarnessError):
            with contextlib.redirect_stdout(io.StringIO()):
                HARNESS.start_run(self.args)

    def test_unknown_protocol_fails_closed_and_cannot_be_upgraded(self) -> None:
        for invalid_protocol in (999, True, "1"):
            manifest = self.read("manifest")
            manifest["harness_protocol_version"] = invalid_protocol
            self.write("manifest", manifest)
            result = HARNESS.evaluate(str(self.run_dir))
            self.assertIn(
                "protocol_version_unsupported",
                {item["code"] for item in result.blockers},
            )
        artifacts = [self.read(key) for key in HARNESS.ARTIFACTS]
        with self.assertRaisesRegex(HARNESS.HarnessError, "unsupported Harness protocol"):
            HARNESS.upgrade_artifacts_to_v3(*artifacts)

    def test_versioned_run_cannot_claim_a_legacy_schema(self) -> None:
        for key in HARNESS.ARTIFACTS:
            artifact = self.read(key)
            artifact["schema_version"] = 1
            self.write(key, artifact)
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertIn(
            "protocol_schema_downgrade",
            {item["code"] for item in result.blockers},
        )
        artifacts = [self.read(key) for key in HARNESS.ARTIFACTS]
        with self.assertRaisesRegex(
            HARNESS.HarnessError,
            "protocol-versioned run that claims a legacy artifact schema",
        ):
            HARNESS.upgrade_artifacts_to_v3(*artifacts)

    def test_finalize_cannot_launder_a_versioned_legacy_schema(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        self.mark_device()
        self.mark_functional()
        for key in HARNESS.ARTIFACTS:
            artifact = self.read(key)
            artifact["schema_version"] = 1
            self.write(key, artifact)
        with self.assertRaisesRegex(
            HARNESS.HarnessError,
            "protocol-versioned run that claims a legacy artifact schema",
        ):
            self.finalize()
        self.assertTrue(
            all(self.read(key)["schema_version"] == 1 for key in HARNESS.ARTIFACTS)
        )

    def test_phase_is_derived_monotonically_from_artifacts(self) -> None:
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "initialized")
        self.mark_context()
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "context_ready")
        self.mark_evidence()
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "evidence_ready")
        self.mark_scope()
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "scope_approved")
        self.mark_ui_not_applicable()
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "ui_prototype_approved")
        self.mark_implemented()
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "implemented")
        self.mark_wired()
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "wired")
        self.mark_build()
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "build_passed")

    def test_unversioned_critical_graph_claim_needs_local_confirmation(self) -> None:
        self.mark_context()
        self.mark_evidence(local_confirmation=False)
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "context_ready")
        self.assertIn("unconfirmed_graph_claim", {item["code"] for item in result.blockers})

    def test_truncated_graph_result_cannot_be_accepted(self) -> None:
        self.mark_context()
        self.mark_evidence()
        evidence = self.read("evidence")
        evidence["retrieval"]["queries"][1]["truncated"] = True
        self.write("evidence", evidence)
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "context_ready")
        self.assertIn("truncated_graph_accepted", {item["code"] for item in result.blockers})

    def test_unresolved_conflict_stops_before_scope(self) -> None:
        self.mark_context()
        self.mark_evidence()
        evidence = self.read("evidence")
        evidence["conflicts"] = [{
            "id": "C-001",
            "status": "needs_decision",
            "evidence_ids": ["E-001"],
            "resolution": "",
        }]
        self.write("evidence", evidence)
        self.mark_scope()
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "evidence_ready")
        self.assertIn("needs_decision", {item["code"] for item in result.blockers})

    def test_accepted_unknown_evidence_must_be_deferred(self) -> None:
        self.mark_context()
        self.mark_evidence()
        evidence = self.read("evidence")
        evidence["conflicts"] = [{
            "id": "C-001",
            "status": "accepted_unknown",
            "evidence_ids": ["E-001"],
            "resolution": "External capability remains unknown",
        }]
        self.write("evidence", evidence)
        self.mark_scope(strategy="equivalent")
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "evidence_ready")
        self.assertIn("accepted_unknown_not_deferred", {item["code"] for item in result.blockers})
        self.mark_scope(strategy="defer")
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "scope_approved")

    def test_build_pass_does_not_promote_zero_caller_skeleton(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        traceability = self.read("traceability")
        traceability["skeleton_audit"]["zero_callers"] = ["switchCamera"]
        self.write("traceability", traceability)
        self.mark_build()
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "implemented")
        self.assertEqual(result.claim_level, "已编码")

    def test_ui_review_gate_blocks_implementation_until_human_approval(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        self.mark_implemented()
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "scope_approved")
        self.assertIn("ui_review_pending", {item["code"] for item in result.warnings})
        self.assertIn("ui_review_bypassed", {item["code"] for item in result.blockers})
        self.assertEqual(result.disposition, "needs_rework")

        with self.assertRaises(HARNESS.HarnessError):
            self.mark_ui_approved()
        traceability = self.read("traceability")
        traceability["changes"] = []
        self.write("traceability", traceability)
        _, prototype, _ = self.mark_ui_approved()
        self.mark_implemented()
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "implemented")
        self.assertNotIn("ui_review_pending", {item["code"] for item in result.warnings})

        prototype.write_text("<main>Changed after review</main>\n", encoding="utf-8")
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "scope_approved")
        self.assertIn("ui_review_artifact_changed", {item["code"] for item in result.blockers})

    def test_ui_review_requires_scope_approval(self) -> None:
        with self.assertRaises(HARNESS.HarnessError):
            self.record_ui_review("not_applicable")

    def test_ui_review_is_invalidated_when_evidence_or_scope_changes(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        self.mark_ui_approved()
        parity = self.read("parity")
        parity["items"][0]["behavior"] = "Changed after visual approval"
        self.write("parity", parity)
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "context_ready")
        self.assertIn("review_scope_package_stale", {item["code"] for item in result.blockers})
        self.approve_scope_fixture()
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "scope_approved")
        self.assertIn("ui_review_scope_changed", {item["code"] for item in result.blockers})

    def test_analysis_scope_can_verify_while_ui_review_is_pending(self) -> None:
        manifest = self.read("manifest")
        manifest["mode"] = "analysis"
        self.write("manifest", manifest)
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "scope_approved")
        self.assertFalse(result.blockers)
        self.assertIn("ui_review_pending", {item["code"] for item in result.warnings})
        args = argparse.Namespace(run_dir=str(self.run_dir), minimum=None, json=False)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(HARNESS.verify_run(args), 0)

    def test_ui_review_not_applicable_requires_a_receipt(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        parity = self.read("parity")
        parity["ui_review"] = {
            "status": "not_applicable",
            "reviewer_kind": "",
            "reviewer": "",
            "basis": "",
            "reviewed_at": None,
            "artifacts": [],
        }
        self.write("parity", parity)
        self.mark_implemented()
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "scope_approved")
        self.assertIn("ui_review_receipt", {item["code"] for item in result.blockers})

    def test_ui_review_rejects_ephemeral_external_artifacts(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        external_root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: external_root.rmdir())
        layout_spec = external_root / "LAYOUT_SPEC.md"
        prototype = external_root / "prototype.html"
        layout_spec.write_text("# External layout\n", encoding="utf-8")
        prototype.write_text("<main>External prototype</main>\n", encoding="utf-8")
        self.addCleanup(layout_spec.unlink)
        self.addCleanup(prototype.unlink)
        with self.assertRaises(HARNESS.HarnessError):
            self.record_ui_review(
                "approved",
                layout_spec=str(layout_spec),
                prototypes=[str(prototype)],
            )

    def test_ui_review_resolves_relative_artifacts_from_run_directory(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        ui_dir = self.run_dir / "ui"
        ui_dir.mkdir()
        (ui_dir / "LAYOUT_SPEC.md").write_text(
            layout_spec_text(["live"]),
            encoding="utf-8",
        )
        (ui_dir / "prototype.html").write_text(
            prototype_html("live"),
            encoding="utf-8",
        )
        write_test_png(ui_dir / "android.png")
        self.record_ui_review(
            "approved",
            layout_spec="ui/LAYOUT_SPEC.md",
            prototypes=["live=ui/prototype.html"],
            baselines=["live=ui/android.png"],
            android_sources=[
                "controller=EntryFragment.java",
                "layout=fragment_entry.xml",
                "renderer=EntryAdapter.java",
                "resources_drawable=live_background.xml",
                "resources_values=live_resources.xml",
            ],
            android_source_evidence=[
                "controller=E-CONTROLLER",
                "layout=E-LAYOUT",
                "renderer=E-RENDERER",
                "resources_drawable=E-DRAWABLE",
                "resources_values=E-VALUES",
            ],
        )
        review = self.read("parity")["ui_review"]
        self.assertEqual(review["status"], "approved")
        self.assertTrue(all(Path(item["path"]).is_file() for item in review["artifacts"]))

    def test_ui_review_rejects_a_subset_of_the_approved_state_inventory(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        offline_frame = self.run_dir / "evidence" / "android-offline-frame.png"
        write_test_png(offline_frame)
        evidence = self.read("evidence")
        evidence["items"].append({
            "id": "E-FRAME-OFFLINE",
            "claim": "Android recording defines the canonical offline UI state",
            "confidence": "confirmed",
            "critical": False,
            "direct": True,
            "sources": [{
                "type": "recording_frame",
                "locator": "recording.mp4@00:00:02",
                "path": str(offline_frame.resolve()),
                "sha256": HARNESS.file_sha256(offline_frame),
                "state_id": "offline",
                "timestamp": "00:00:02",
            }],
        })
        self.write("evidence", evidence)
        parity = self.read("parity")
        parity["ui_scope"]["states"].append({
            "id": "offline",
            "android_timestamp": "00:00:02",
            "account_or_room": "test-account / room 321",
            "theme": "dark",
            "evidence_ids": ["E-FRAME-OFFLINE"],
            "acceptance_ids": ["A-001"],
            "required_roi_ids": ["channel_header"],
            "components": parity["ui_scope"]["states"][0]["components"],
            "interaction_contract": dict(
                parity["ui_scope"]["states"][0]["interaction_contract"]
            ),
        })
        self.write("parity", parity)
        self.approve_scope_fixture()
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "scope_approved")
        with self.assertRaisesRegex(HARNESS.HarnessError, "state inventory exactly"):
            self.mark_ui_approved()

    def test_legacy_run_without_ui_review_remains_resumable(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        self.downgrade_to_legacy_schema()
        self.mark_implemented()
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "implemented")
        self.assertIn("legacy_ui_review_not_enforced", {item["code"] for item in result.warnings})
        self.assertIn(
            "protocol_version_missing",
            {item["code"] for item in result.delivery_blockers},
        )

    def test_review_ui_upgrades_a_legacy_run_to_schema_v3(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        self.downgrade_to_legacy_schema()
        self.mark_ui_not_applicable()
        self.assertTrue(all(self.read(key)["schema_version"] == 3 for key in HARNESS.ARTIFACTS))
        self.assertEqual(
            self.read("manifest")["harness_protocol_version"],
            HARNESS.HARNESS_PROTOCOL_VERSION,
        )
        self.assertEqual(self.read("manifest")["gate_versions"]["ui_review"], 2)
        self.mark_implemented()
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "implemented")

    def test_review_ui_recovers_an_interrupted_legacy_schema_upgrade(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        self.downgrade_to_legacy_schema()
        evidence = self.read("evidence")
        evidence["schema_version"] = 2
        self.write("evidence", evidence)
        self.assertIn(
            "schema_version_mismatch",
            {item["code"] for item in HARNESS.evaluate(str(self.run_dir)).blockers},
        )
        self.mark_ui_not_applicable()
        self.assertTrue(all(self.read(key)["schema_version"] == 3 for key in HARNESS.ARTIFACTS))

    def test_gate_enabled_run_cannot_delete_ui_review_to_bypass_it(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        parity = self.read("parity")
        del parity["ui_review"]
        self.write("parity", parity)
        self.mark_implemented()
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "scope_approved")
        codes = {item["code"] for item in result.blockers}
        self.assertIn("ui_review_missing", codes)
        self.assertIn("ui_review_bypassed", codes)

    def test_new_run_cannot_delete_only_the_ui_review_marker(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        manifest = self.read("manifest")
        del manifest["gate_versions"]["ui_review"]
        self.write("manifest", manifest)
        self.mark_implemented()
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "scope_approved")
        codes = {item["code"] for item in result.blockers}
        self.assertIn("ui_review_gate_marker_invalid", codes)
        self.assertIn("ui_review_bypassed", codes)

    def test_schema_v2_run_cannot_delete_both_ui_review_fields(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        manifest = self.read("manifest")
        manifest.pop("gate_versions", None)
        self.write("manifest", manifest)
        parity = self.read("parity")
        parity.pop("ui_review", None)
        self.write("parity", parity)
        self.mark_implemented()
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "scope_approved")
        codes = {item["code"] for item in result.blockers}
        self.assertIn("ui_review_missing", codes)
        self.assertIn("ui_review_gate_marker_invalid", codes)
        self.assertIn("ui_review_bypassed", codes)

    def test_build_receipt_is_bound_to_current_worktree(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        new_change = self.harmony / "new-change.ets"
        new_change.write_text("changed after build\n", encoding="utf-8")
        self.exclude_harmony_change(new_change, "Synthetic post-build drift for this receipt test")
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "wired")

    def test_build_receipt_rejects_a_fake_text_hap(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        manifest = self.read("manifest")
        verification = self.read("verification")
        fake_hap = self.run_dir / "artifacts" / "fake-text.hap"
        fake_hap.write_text("this is not a Harmony package\n", encoding="utf-8")
        fake_record = {
            "path": str(fake_hap.resolve()),
            "sha256": HARNESS.file_sha256(fake_hap),
        }
        verification["build"]["artifact_path"] = fake_record["path"]
        verification["build"]["artifact_sha256"] = fake_record["sha256"]
        verification["build"]["runner_receipt"]["artifact"] = fake_record
        valid, issues = HARNESS.validate_build_receipt(
            verification["build"],
            self.current_harmony_snapshot(),
            str(self.harmony),
            manifest["artifact_root"],
            HARNESS.SCHEMA_VERSION,
        )
        self.assertFalse(valid)
        self.assertIn("build_artifact_invalid", {code for code, _ in issues})

    def test_build_receipt_rejects_a_non_hvigor_command(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        manifest = self.read("manifest")
        verification = self.read("verification")
        verification["build"]["command_argv"] = [
            "python3",
            "build.py",
            "assembleHap",
            "--mode",
            "module",
            "-p",
            "product=default",
            "-p",
            "buildMode=debug",
        ]
        verification["build"]["command"] = shlex.join(
            verification["build"]["command_argv"]
        )
        valid, issues = HARNESS.validate_build_receipt(
            verification["build"],
            self.current_harmony_snapshot(),
            str(self.harmony),
            manifest["artifact_root"],
            HARNESS.SCHEMA_VERSION,
        )
        self.assertFalse(valid)
        self.assertIn("build_command_invalid", {code for code, _ in issues})

    def test_build_receipt_rejects_a_fake_tmp_hvigorw(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        manifest = self.read("manifest")
        verification = self.read("verification")
        with tempfile.TemporaryDirectory(dir="/tmp") as fake_root_value:
            fake_tool = Path(fake_root_value) / "hvigorw"
            fake_tool.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            fake_tool.chmod(0o755)
            verification["build"]["command_argv"][0] = str(fake_tool)
            verification["build"]["command"] = shlex.join(
                verification["build"]["command_argv"]
            )
            valid, issues = HARNESS.validate_build_receipt(
                verification["build"],
                self.current_harmony_snapshot(),
                str(self.harmony),
                manifest["artifact_root"],
                HARNESS.SCHEMA_VERSION,
            )
        self.assertFalse(valid)
        self.assertIn("build_command_invalid", {code for code, _ in issues})

    def test_run_build_rejects_a_stale_hap_not_regenerated_by_hvigor(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        self.mark_static()
        stale_hap = self.harmony / "build" / "default" / "stale-entry.hap"
        stale_hap.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(stale_hap, "w") as package:
            package.writestr("old-module.json", "{}\n")
        stale_sha256 = HARNESS.file_sha256(stale_hap)
        command_argv = [
            HVIGORW,
            "assembleHap",
            "--mode",
            "module",
            "-p",
            "product=default",
            "-p",
            "buildMode=debug",
        ]
        real_subprocess_run = subprocess.run

        def execute_without_artifact(
            command: list[str],
            *run_args: object,
            **run_kwargs: object,
        ) -> subprocess.CompletedProcess:
            if command and command[0] == HVIGORW:
                return subprocess.CompletedProcess(
                    command_argv,
                    0,
                    stdout=b"BUILD SUCCESSFUL but produced no requested package\n",
                )
            return real_subprocess_run(command, *run_args, **run_kwargs)

        args = argparse.Namespace(
            run_dir=str(self.run_dir),
            artifact=str(stale_hap),
            artifact_copy=str(self.run_dir / "artifacts" / "stale-copy.hap"),
            log=str(self.run_dir / "evidence" / "stale-hvigor.log"),
            command=command_argv,
        )
        def bounded_runner(argv, **kwargs):
            result = execute_without_artifact(argv, cwd=str(kwargs["cwd"]))
            Path(kwargs["log_path"]).write_bytes(result.stdout)
            return {"status": "exited", "exit_code": result.returncode,
                    "log_sha256": HARNESS.file_sha256(Path(kwargs["log_path"]))}

        with mock.patch.object(
            HARNESS.contract("runtime"),
            "run_process",
            side_effect=bounded_runner,
        ):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(HARNESS.run_build_run(args), 4)
        failed_build = HARNESS.read_json(self.run_dir / "verification-report.json")["build"]
        self.assertIn("did not regenerate", failed_build["failure_reason"])
        self.assertFalse(failed_build["runner_receipt"]["artifact_regenerated"])
        self.assertTrue(stale_hap.is_file())
        self.assertEqual(HARNESS.file_sha256(stale_hap), stale_sha256)

    def test_run_build_wrapper_records_the_executed_hvigor_receipt(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        self.mark_static()
        hvigor_output = self.harmony / "build" / "default" / "entry.hap"
        command_argv = [
            HVIGORW,
            "assembleHap",
            "--mode",
            "module",
            "-p",
            "product=default",
            "-p",
            "buildMode=debug",
        ]

        real_subprocess_run = subprocess.run

        def execute_hvigor(
            command: list[str],
            *run_args: object,
            **run_kwargs: object,
        ) -> subprocess.CompletedProcess:
            if command and command[0] == HVIGORW:
                hvigor_output.parent.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(hvigor_output, "w") as package:
                    package.writestr("module.json", '{"module":{"name":"entry"}}\n')
                return subprocess.CompletedProcess(
                    command_argv,
                    0,
                    stdout=b"BUILD SUCCESSFUL\n",
                )
            return real_subprocess_run(command, *run_args, **run_kwargs)

        args = argparse.Namespace(
            run_dir=str(self.run_dir),
            artifact=str(hvigor_output),
            artifact_copy=str(self.run_dir / "artifacts" / "wrapper-entry.hap"),
            log=str(self.run_dir / "evidence" / "wrapper-hvigor.log"),
            command=command_argv,
        )
        def bounded_runner(argv, **kwargs):
            result = execute_hvigor(argv, cwd=str(kwargs["cwd"]))
            Path(kwargs["log_path"]).write_bytes(result.stdout)
            return {"status": "exited", "exit_code": result.returncode,
                    "log_sha256": HARNESS.file_sha256(Path(kwargs["log_path"]))}

        with mock.patch.object(
            HARNESS.contract("runtime"),
            "run_process",
            side_effect=bounded_runner,
        ) as run:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(HARNESS.run_build_run(args), 0)
        hvigor_call = next(
            call for call in run.call_args_list
            if call.args and call.args[0] and call.args[0][0] == HVIGORW
        )
        self.assertEqual(str(hvigor_call.kwargs["cwd"]), str(self.harmony.resolve()))
        build = self.read("verification")["build"]
        self.assertEqual(build["command_argv"], command_argv)
        self.assertEqual(build["runner_receipt"]["runner"], "migration_harness.run-build")
        self.assertTrue(zipfile.is_zipfile(build["artifact_path"]))
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "build_passed")

    def test_same_branch_harmony_head_advance_preserves_context_but_invalidates_build(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        committed_change = self.harmony / "committed-change.ets"
        committed_change.write_text("new commit\n", encoding="utf-8")
        self.exclude_harmony_change(
            committed_change,
            "Synthetic same-branch HEAD advancement for this receipt test",
        )
        git(self.harmony, "add", "committed-change.ets")
        git(self.harmony, "commit", "-q", "-m", "advance harmony head")
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "wired")
        self.assertNotIn("source_snapshot_changed", {item["code"] for item in result.blockers})
        self.assertIn("harmony_head_advanced", {item["code"] for item in result.warnings})

    def test_android_source_drift_invalidates_context(self) -> None:
        self.reach_scope()
        (self.android / "changed.java").write_text("class Changed {}\n", encoding="utf-8")
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "initialized")
        self.assertIn("android_source_changed", {item["code"] for item in result.blockers})

    def test_device_visual_functional_and_delivery_require_separate_receipts(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        self.mark_ui_approved()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        self.mark_device()
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "device_smoke_passed")
        self.mark_visual()
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "visual_parity_passed")
        self.mark_functional()
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "functional_parity_passed")
        self.assertEqual(self.finalize(), 0)
        self.assertEqual(HARNESS.evaluate(str(self.run_dir)).phase, "delivery_ready")

    def test_build_passed_cannot_pass_default_finalize_verification(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        default_args = argparse.Namespace(run_dir=str(self.run_dir), minimum=None, json=False)
        build_args = argparse.Namespace(
            run_dir=str(self.run_dir),
            minimum="build_passed",
            json=False,
        )
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(HARNESS.verify_run(default_args), 2)
            self.assertEqual(HARNESS.verify_run(build_args), 0)

    def test_prototype_approval_does_not_equal_implementation_visual_pass(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        self.mark_ui_approved()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        self.mark_device()
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "device_smoke_passed")
        self.assertFalse(result.gates["visual_parity_passed"])
        self.assertFalse(result.gates["delivery_ready"])

    def test_visual_rejection_marks_needs_rework_but_preserves_build_receipt(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        self.mark_ui_approved()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        self.mark_device()
        self.mark_visual("rejected", score=0.4)
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "device_smoke_passed")
        self.assertEqual(result.disposition, "needs_rework")
        build_args = argparse.Namespace(
            run_dir=str(self.run_dir),
            minimum="build_passed",
            json=False,
        )
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(HARNESS.verify_run(build_args), 0)

    def test_visual_human_approval_cannot_override_failed_automatic_check(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        self.mark_ui_approved()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        self.mark_device()
        with self.assertRaises(HARNESS.HarnessError):
            self.mark_visual("approved", score=0.4)

    def test_blocked_no_device_never_finalizes(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        self.mark_device("blocked_no_device")
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "build_passed")
        self.assertEqual(result.disposition, "blocked_no_device")
        self.assertIn("blocked_no_device", {item["code"] for item in result.delivery_blockers})
        self.assertEqual(self.finalize(), 2)

    def test_device_receipt_must_use_the_recorded_hap(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        self.mark_device()
        verification = self.read("verification")
        verification["device"]["environment"]["hap_sha256"] = "wrong-hap"
        self.write("verification", verification)
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "build_passed")
        self.assertIn("device_hap_mismatch", {item["code"] for item in result.delivery_blockers})

    def test_functional_receipt_must_cover_all_acceptance_ids(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        self.mark_device()
        verification = self.read("verification")
        verification["functional"] = {
            "status": "passed",
            "source_snapshot": self.current_harmony_snapshot(),
            "cases": [{
                "id": "A-OTHER",
                "status": "passed",
                "evidence": [self.evidence_file("functional-other.txt")],
            }],
        }
        self.write("verification", verification)
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "visual_parity_passed")
        self.assertIn("functional_cases_incomplete", {
            item["code"] for item in result.delivery_blockers
        })

    def test_four_documents_become_stale_when_one_file_changes(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        self.mark_device()
        self.mark_functional()
        self.assertEqual(self.finalize(), 0)
        (self.run_dir / "鸿蒙技术方案.md").write_text(
            "# 鸿蒙技术方案\n## 可行性核查\nchanged after finalize\n",
            encoding="utf-8",
        )
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "functional_parity_passed")
        self.assertEqual(result.disposition, "needs_rework")
        self.assertIn("document_invalid", {item["code"] for item in result.delivery_blockers})

    def test_delivery_documents_become_stale_when_manifest_contract_changes(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        self.mark_device()
        self.mark_functional()
        self.assertEqual(self.finalize(), 0)
        manifest = self.read("manifest")
        manifest["goal"] = "changed delivery goal"
        self.write("manifest", manifest)
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "functional_parity_passed")
        self.assertEqual(result.disposition, "needs_rework")
        self.assertIn("documents_stale", {item["code"] for item in result.delivery_blockers})

    def test_artifact_root_cannot_hide_a_source_repository(self) -> None:
        args = argparse.Namespace(**vars(self.args))
        args.run_dir = str(self.harmony / "another-harness")
        args.artifact_root = str(self.harmony)
        with self.assertRaises(HARNESS.HarnessError):
            with contextlib.redirect_stdout(io.StringIO()):
                HARNESS.start_run(args)

    def test_post_implementation_ui_review_cannot_be_replaced(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        layout, prototype, baseline = self.mark_ui_approved()
        self.mark_implemented()
        with self.assertRaises(HARNESS.HarnessError):
            self.record_ui_review(
                "approved",
                layout_spec=str(layout),
                prototypes=[f"live={prototype}"],
                baselines=[f"live={baseline}"],
                android_sources=[
                    "controller=EntryFragment.java",
                    "layout=fragment_entry.xml",
                    "renderer=EntryAdapter.java",
                    "resources_drawable=live_background.xml",
                    "resources_values=live_resources.xml",
                ],
                android_source_evidence=[
                    "controller=E-CONTROLLER",
                    "layout=E-LAYOUT",
                    "renderer=E-RENDERER",
                    "resources_drawable=E-DRAWABLE",
                    "resources_values=E-VALUES",
                ],
            )

    def test_visual_comparison_report_is_harness_generated_and_immutable(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        self.mark_ui_approved()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        self.mark_device()
        capture = self.run_dir / "evidence" / "harmony-report-test.png"
        self.register_capture_fixture(capture)
        fake_report = self.run_dir / "evidence" / "agent-supplied-report.json"
        fake_report.write_text(
            json.dumps({"status": "passed", "score": 1.0}) + "\n",
            encoding="utf-8",
        )
        with self.assertRaises(HARNESS.HarnessError):
            HARNESS.compare_visual_run(argparse.Namespace(
                run_dir=str(self.run_dir),
                state_id="live",
                harmony_capture=str(capture),
                comparison_report=str(fake_report),
            ))

        report = self.run_dir / "evidence" / "harness-visual-report.json"
        with contextlib.redirect_stdout(io.StringIO()):
            HARNESS.compare_visual_run(argparse.Namespace(
                run_dir=str(self.run_dir),
                state_id="live",
                harmony_capture=str(capture),
                comparison_report=str(report),
            ))
        comparison = HARNESS.read_json(report)
        self.assertEqual(comparison["status"], "passed")
        self.assertEqual(
            {item["pair"] for item in comparison["comparisons"]},
            {"android_to_harmony", "prototype_to_harmony"},
        )
        self.assertTrue(all(
            item["metric"] == "masked-windowed-ssim+mae"
            and item["threshold"]
            == HARNESS.VISUAL_METRIC_POLICIES["masked-windowed-ssim+mae"]["minimum_ssim"]
            and item["maximum_normalized_mae"]
            == HARNESS.VISUAL_METRIC_POLICIES["masked-windowed-ssim+mae"]["maximum_normalized_mae"]
            and item["normalized_mae"] == 0.0
            for item in comparison["comparisons"]
        ))

        comparison["comparisons"][0]["score"] = 0.0
        report.write_text(json.dumps(comparison) + "\n", encoding="utf-8")
        approval = self.run_dir / "approvals" / "tampered-report-review.txt"
        approval.parent.mkdir(parents=True, exist_ok=True)
        approval.write_text("Human reviewed the comparison.\n", encoding="utf-8")
        review_args = argparse.Namespace(
            run_dir=str(self.run_dir),
            state_id="live",
            decision="approved",
            reviewer="Human Reviewer",
            basis="Three-way comparison",
            approval_reference="USER-VISUAL-TAMPER-TEST",
            approval_evidence=str(approval),
            comparison_report=str(report),
        )
        with self.assertRaises(HARNESS.HarnessError):
            HARNESS.review_visual_run(review_args)

    def test_review_visual_cli_records_a_validated_receipt(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        self.mark_ui_approved()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        self.mark_device()
        capture = self.run_dir / "evidence" / "cli-harmony-live.png"
        report = self.run_dir / "evidence" / "cli-visual-live.json"
        approval = self.run_dir / "approvals" / "cli-visual-live.txt"
        self.register_capture_fixture(capture)
        approval.parent.mkdir(parents=True, exist_ok=True)
        approval.write_text("CLI human approval evidence.\n", encoding="utf-8")
        comparison_result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "migration_harness.py"),
                "compare-visual",
                "--run-dir", str(self.run_dir),
                "--state-id", "live",
                "--harmony-capture", str(capture),
                "--comparison-report", str(report),
            ],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(comparison_result.returncode, 0, comparison_result.stderr)
        pending = HARNESS.read_json(self.run_dir / HARNESS.ARTIFACTS["verification"])
        self.assertEqual(pending["visual"]["states"][0]["status"], "comparison_ready")
        self.assertIsNone(pending["visual"]["states"][0]["human_review"])

        review_result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "migration_harness.py"),
                "review-visual",
                "--run-dir", str(self.run_dir),
                "--state-id", "live",
                "--decision", "approved",
                "--reviewer", "Human Reviewer",
                "--basis", "CLI three-way comparison",
                "--approval-reference", "USER-VISUAL-CLI-TEST",
                "--approval-evidence", str(approval),
                "--comparison-report", str(report),
            ],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(review_result.returncode, 0, review_result.stderr)
        payload = HARNESS.read_json(self.run_dir / HARNESS.ARTIFACTS["verification"])
        state = payload["visual"]["states"][0]
        self.assertTrue(HARNESS.snapshot_matches(state["source_snapshot"], self.current_harmony_snapshot()))
        self.assertEqual(state["hap_sha256"], payload["build"]["artifact_sha256"])
        self.assertTrue(state["device_environment_sha256"])

    def test_each_visual_state_is_bound_to_its_own_source_snapshot(self) -> None:
        self.mark_context()
        self.mark_evidence()
        self.mark_scope()
        offline_frame = self.run_dir / "evidence" / "android-offline-state.png"
        write_test_png(offline_frame)
        evidence = self.read("evidence")
        evidence["items"].append({
            "id": "E-FRAME-OFFLINE",
            "claim": "Android frame defines the offline visual state",
            "confidence": "confirmed",
            "critical": False,
            "direct": True,
            "sources": [{
                "type": "recording_frame",
                "locator": "recording.mp4@00:00:01-offline",
                "path": str(offline_frame.resolve()),
                "sha256": HARNESS.file_sha256(offline_frame),
                "state_id": "offline",
                "timestamp": "00:00:01",
            }],
        })
        self.write("evidence", evidence)
        parity = self.read("parity")
        parity["ui_scope"]["states"].append({
            "id": "offline",
            "android_timestamp": "00:00:01",
            "account_or_room": "test-account / room 321",
            "theme": "dark",
            "evidence_ids": ["E-FRAME-OFFLINE"],
            "acceptance_ids": ["A-001"],
            "required_roi_ids": ["channel_header"],
            "components": parity["ui_scope"]["states"][0]["components"],
            "interaction_contract": dict(
                parity["ui_scope"]["states"][0]["interaction_contract"]
            ),
        })
        self.write("parity", parity)
        self.approve_scope_fixture()
        ui_root = self.run_dir / "ui"
        ui_root.mkdir(parents=True, exist_ok=True)
        layout = ui_root / "LAYOUT_SPEC.md"
        live_prototype = ui_root / "prototype-live.html"
        offline_prototype = ui_root / "prototype-offline.html"
        live_baseline = ui_root / "android-live.png"
        offline_baseline = ui_root / "android-offline.png"
        layout.write_text(layout_spec_text(["live", "offline"]), encoding="utf-8")
        live_prototype.write_text(prototype_html("live"), encoding="utf-8")
        offline_prototype.write_text(prototype_html("offline"), encoding="utf-8")
        write_test_png(live_baseline)
        write_test_png(offline_baseline)
        self.record_ui_review(
            "approved",
            layout_spec=str(layout),
            prototypes=[f"live={live_prototype}", f"offline={offline_prototype}"],
            baselines=[f"live={live_baseline}", f"offline={offline_baseline}"],
            android_sources=[
                "controller=EntryFragment.java",
                "layout=fragment_entry.xml",
                "renderer=EntryAdapter.java",
                "resources_drawable=live_background.xml",
                "resources_values=live_resources.xml",
            ],
            android_source_evidence=[
                "controller=E-CONTROLLER",
                "layout=E-LAYOUT",
                "renderer=E-RENDERER",
                "resources_drawable=E-DRAWABLE",
                "resources_values=E-VALUES",
            ],
        )
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        self.mark_device()
        self.mark_visual(state_id="live")
        implementation_change = self.harmony / "implementation-change.ets"
        implementation_change.write_text("changed\n", encoding="utf-8")
        self.exclude_harmony_change(
            implementation_change,
            "Synthetic source drift between visual state receipts",
        )
        self.mark_build()
        self.mark_device()
        self.mark_visual(state_id="offline")
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "device_smoke_passed")
        self.assertEqual(result.disposition, "needs_rework")
        self.assertIn(
            "visual_state_snapshot_stale",
            {item["code"] for item in result.delivery_blockers},
        )

    def test_manual_evidence_outside_artifact_root_is_rejected(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        outside = self.harmony / "outside-device-evidence.txt"
        outside.write_text("outside case directory\n", encoding="utf-8")
        self.exclude_harmony_change(
            outside,
            "Synthetic out-of-artifact-root evidence for receipt validation",
        )
        self.mark_build()
        self.mark_device()
        verification = self.read("verification")
        verification["device"]["cases"][0]["evidence"] = [{
            "path": str(outside),
            "sha256": HARNESS.file_sha256(outside),
        }]
        self.write("verification", verification)
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "build_passed")
        self.assertEqual(result.disposition, "needs_rework")
        self.assertIn("device_case_evidence", {item["code"] for item in result.delivery_blockers})

    def test_failed_build_is_needs_rework_and_opens_a_blocker(self) -> None:
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        verification = self.read("verification")
        verification["static"] = {
            "status": "failed",
            "checks": ["compile"],
            "evidence": "failed",
        }
        verification["build"] = {
            "status": "failed",
            "command": "node hvigorw.js assembleHap",
            "exit_code": 1,
            "evidence": "BUILD FAILED",
            "source_snapshot": self.current_harmony_snapshot(),
            "artifact_path": "",
            "artifact_sha256": "",
        }
        self.write("verification", verification)
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "wired")
        self.assertEqual(result.disposition, "needs_rework")
        self.assertFalse(result.gates["no_open_blocker"])

    def test_harness_artifacts_inside_harmony_repo_do_not_invalidate_build(self) -> None:
        self.run_dir = self.harmony / "docs" / "migration-cases" / "feature.test" / "harness"
        self.args.run_dir = str(self.run_dir)
        self.args.artifact_root = None
        with contextlib.redirect_stdout(io.StringIO()):
            HARNESS.start_run(self.args)
        self.reach_scope()
        self.mark_implemented()
        self.mark_wired()
        self.mark_build()
        result = HARNESS.evaluate(str(self.run_dir))
        self.assertEqual(result.phase, "build_passed")


if __name__ == "__main__":
    unittest.main()
