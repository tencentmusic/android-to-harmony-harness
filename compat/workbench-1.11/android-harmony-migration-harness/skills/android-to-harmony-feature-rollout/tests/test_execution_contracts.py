from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("harness_execution_tested", ROOT / "scripts/harness_execution.py")
EXECUTION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(EXECUTION)
FIXTURES = ROOT / "tests/fixtures/official-recommend"


class ExecutionContractTests(unittest.TestCase):
    """Synthetic validator tests, never evidence that the business or a device passed."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.artifacts = self.root / "artifacts"
        self.android = self.root / "android"
        self.harmony = self.root / "harmony"
        for path in (self.artifacts, self.android, self.harmony):
            path.mkdir()
        source = self.android / "Entry.java"
        source.write_text("class Entry {}\n", encoding="utf-8")
        self.executor = self.root / "offline-observer"
        self.executor.write_text("#!/bin/sh\n# Test receipt identity only; never a real device runner.\nexit 0\n", encoding="utf-8")
        self.executor.chmod(0o755)
        self.snapshot = {"root": str(self.harmony), "branch": "test", "head": "a" * 40,
                         "worktree_fingerprint": "b" * 64}
        self.manifest = {"run_id": "RUN-TEST", "artifact_root": str(self.artifacts),
                         "android": {"root": str(self.android)}, "harmony": {"root": str(self.harmony)},
                         "application": {"bundle_name": "example.fixture.app", "target": "DEVICE-FIXTURE"},
                         "implementation_actor_id": "implementer-agent"}
        self.build = {"artifact_sha256": "c" * 64}
        self.data = json.loads((FIXTURES / "data.json").read_text(encoding="utf-8"))
        fixture_record = self.save("fixture.json", self.data)
        self.parity = json.loads((FIXTURES / "scenarios.json").read_text(encoding="utf-8"))
        self.parity["items"] = []
        for scenario in self.parity["scenarios"]:
            scenario.update({"parity_ids": [f"P-{scenario['id']}"], "source_evidence_ids": ["E-SOURCE"],
                             "required_execution_kind": "contract_executed", "source_files": [self.record(source)],
                             "mandatory_regression": scenario["id"] in {"S-FIRST", "S-OPTIONAL"},
                             "fixture": {"id": self.data["fixture_id"], "status": "ready", "artifact": fixture_record}})
            self.parity["items"].append({"id": f"P-{scenario['id']}", "strategy": "equivalent",
                                          "acceptance_ids": scenario["acceptance_ids"]})
        self.evidence = {"items": [{"id": "E-SOURCE", "sources": [self.record(source)]}]}

    def record(self, path: Path) -> dict:
        return {"path": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

    def save(self, relative: str, payload: dict) -> dict:
        path = self.artifacts / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
        return self.record(path)

    def scenario(self, sid: str = "S-FIRST") -> dict:
        return next(item for item in self.parity["scenarios"] if item["id"] == sid)

    def make_case(self, sid: str = "S-FIRST", *, device: bool = False) -> tuple[dict, dict]:
        scenario = self.scenario(sid)
        execution_kind = "device_observed" if device else "contract_executed"
        if device:
            scenario["required_execution_kind"] = execution_kind
            for assertion in scenario["assertions"]:
                assertion["observation_kind"] = "ui_snapshot"
        session_id = f"SESSION-{sid}"
        device_identity = {"target": "DEVICE-FIXTURE", "bundle_name": "example.fixture.app",
                           "foreground_bundle": "example.fixture.app"}
        records = []
        for action in scenario["actions"]:
            observation = {"schema_version": 1, "record_type": "harness_action_observation",
                           "session_id": session_id, "scenario_id": sid, "action_id": action["id"],
                           "kind": "ui_snapshot" if device else "contract_result",
                           "observed_at": "2026-09-06T01:00:01Z",
                           "data": self.data["data"][scenario["fixture_case"]],
                           "target": device_identity["target"], "foreground_bundle": device_identity["foreground_bundle"]}
            records.append(self.save(f"{sid}/{action['id']}.json", observation))
        case_id = f"D-{sid}" if device else scenario["acceptance_ids"][0]
        raw = {"schema_version": 1, "record_type": "harness_execution", "run_id": self.manifest["run_id"],
               "scenario_id": sid, "case_ids": list(dict.fromkeys([case_id, *scenario["acceptance_ids"]])),
               "acceptance_ids": scenario["acceptance_ids"], "status": "passed", "execution_kind": execution_kind,
               "source_snapshot": self.snapshot, "hap_sha256": self.build["artifact_sha256"],
               "fixture": {"id": scenario["fixture"]["id"], "sha256": scenario["fixture"]["artifact"]["sha256"]},
               "session": {"id": session_id, "executor": self.record(self.executor),
                           "argv": [str(self.executor), "--offline-fixture", sid], "cwd": str(self.harmony),
                           "exit_code": 0, "started_at": "2026-09-06T01:00:00Z", "finished_at": "2026-09-06T01:00:02Z"},
               "device": device_identity,
               "actions": [{"id": action["id"], "target": action["target"], "status": "completed", "evidence": [records[i]]}
                           for i, action in enumerate(scenario["actions"])],
               "assertions": [{"id": assertion["id"], "observation": records[0]} for assertion in scenario["assertions"]]}
        case = {"id": case_id, "status": "passed", "scenario_id": sid, "execution_kind": execution_kind,
                "acceptance_ids": scenario["acceptance_ids"], "execution": self.save(f"{sid}/execution.json", raw)}
        return case, raw

    def errors(self, case: dict, *, kind: str = "functional") -> list:
        return EXECUTION.validate_case(case, self.parity["scenarios"], self.manifest, self.build, self.snapshot, kind)

    def rewrite(self, case: dict, raw: dict) -> None:
        case["execution"] = self.save(f"{case['scenario_id']}/execution.json", raw)

    def review_fixture(self) -> tuple[dict, dict]:
        case, _ = self.make_case()
        assertions = [item["id"] for item in self.scenario()["assertions"]]
        report = {"schema_version": 1, "record_type": "independent_review", "run_id": self.manifest["run_id"],
                  "source_snapshot": self.snapshot, "implementer_id": "implementer-agent", "reviewer_id": "review-agent",
                  "reviewed_at": "2026-09-06T01:01:00Z", "case_ids": [case["id"]], "assertion_ids": assertions,
                  "case_evidence": [{"case_id": case["id"], "scenario_id": case["scenario_id"],
                                     "execution_sha256": case["execution"]["sha256"], "assertion_ids": assertions,
                                     "decision": "passed"}], "findings": []}
        verification = {"build": self.build, "functional": {"cases": [case]},
                        "independent_review": {"status": "passed", "report": self.save("review.json", report)}}
        return verification, report

    def review_errors(self, verification: dict) -> list:
        return EXECUTION.validate_independent_review(verification, self.parity, self.manifest, self.snapshot)

    def test_templates_and_all_official_regression_scenarios_validate(self) -> None:
        self.assertEqual(EXECUTION.template(), {"execution_contract_version": 1, "scenarios": []})
        self.assertEqual(EXECUTION.validate_scenarios(self.parity, self.evidence, self.manifest), [])
        for scenario in self.parity["scenarios"]:
            with self.subTest(scenario=scenario["id"]):
                case, _ = self.make_case(scenario["id"])
                self.assertEqual(self.errors(case), [])
        source = (ROOT / "scripts/harness_execution.py").read_text(encoding="utf-8")
        self.assertNotIn("1131", source)
        self.assertNotIn("pageSize", source)

    def test_fixture_ready_label_without_actual_artifact_is_not_ready(self) -> None:
        scenario = self.scenario()
        scenario["fixture"].pop("artifact")
        self.assertTrue(EXECUTION.fixture_readiness(scenario, self.manifest))
        scenario["fixture"].update(status="blocked", reason="Server variant unavailable")
        self.assertIn("Server variant unavailable", EXECUTION.fixture_readiness(scenario, self.manifest)[0][1])

    def test_explicitly_deferred_scope_has_no_required_execution(self) -> None:
        for item in self.parity["items"]:
            item["strategy"] = "defer"
        self.parity["scenarios"] = []
        self.assertEqual(EXECUTION.validate_scenarios(self.parity, self.evidence, self.manifest), [])
        self.parity["items"][0]["strategy"] = "equivalent"
        self.assertTrue(EXECUTION.validate_scenarios(self.parity, self.evidence, self.manifest))

    def test_malformed_ledgers_return_issues_instead_of_crashing(self) -> None:
        self.assertTrue(EXECUTION.validate_scenarios([], self.evidence, self.manifest))
        self.parity["items"][0]["acceptance_ids"] = None
        self.assertTrue(EXECUTION.validate_scenarios(self.parity, self.evidence, self.manifest))
        self.assertTrue(EXECUTION.validate_case([], [], self.manifest, self.build, self.snapshot, "device"))

    def test_malformed_scenario_enum_fields_return_issues(self) -> None:
        for path in (("required_execution_kind",), ("fixture", "status"),
                     ("assertions", 0, "action_id"), ("assertions", 0, "type"),
                     ("assertions", 0, "observation_kind")):
            for value in ([], {}, None):
                with self.subTest(path=path, value=value):
                    parity = copy.deepcopy(self.parity)
                    target = parity["scenarios"][0]
                    for token in path[:-1]:
                        target = target[token]
                    target[path[-1]] = value
                    self.assertTrue(EXECUTION.validate_scenarios(parity, self.evidence, self.manifest))

    def test_boolean_is_not_an_integer_contract_or_artifact_version(self) -> None:
        for version in (True, 1.0, "1"):
            with self.subTest(version=version):
                parity = copy.deepcopy(self.parity)
                parity["execution_contract_version"] = version
                self.assertTrue(EXECUTION.validate_scenarios(parity, self.evidence, self.manifest))
                case, raw = self.make_case()
                raw["schema_version"] = version
                self.rewrite(case, raw)
                self.assertTrue(self.errors(case))

    def test_failed_or_unrun_case_cannot_claim_a_passed_raw_execution(self) -> None:
        case, _ = self.make_case()
        for status in ("failed", "blocked", "not_run", None):
            with self.subTest(status=status):
                case["status"] = status
                self.assertTrue(self.errors(case))

    def test_scenario_cannot_borrow_acceptance_from_unrelated_parity(self) -> None:
        self.scenario()["parity_ids"] = self.scenario("S-CACHED")["parity_ids"]
        self.assertTrue(EXECUTION.validate_scenarios(self.parity, self.evidence, self.manifest))

    def test_unasserted_action_still_needs_real_raw_observation(self) -> None:
        case, raw = self.make_case()
        self.scenario()["actions"].append({"id": "ACTION-EXTRA", "kind": "tap", "target": "extra"})
        raw["actions"].append({"id": "ACTION-EXTRA", "target": "extra", "status": "completed",
                               "evidence": [{"path": str(self.artifacts / "missing.json"), "sha256": "0" * 64}]})
        self.rewrite(case, raw)
        self.assertTrue(self.errors(case))

    def test_fixture_identity_and_hash_are_bound(self) -> None:
        scenario = self.scenario()
        scenario["fixture"]["id"] = "OTHER-DATA"
        self.assertTrue(EXECUTION.fixture_readiness(scenario, self.manifest))

    def test_scenarios_require_source_and_acceptance_coverage(self) -> None:
        self.parity["scenarios"].pop()
        self.scenario()["source_evidence_ids"] = ["UNKNOWN"]
        codes = {code for code, _ in EXECUTION.validate_scenarios(self.parity, self.evidence, self.manifest)}
        self.assertIn("scenario_acceptance_coverage", codes)
        self.assertIn("scenario_mapping_invalid", codes)

    def test_assertions_need_a_declared_observation_and_typed_expected_value(self) -> None:
        assertion = self.scenario()["assertions"][0]
        assertion.update(type="count_equals", expected=True)
        self.assertTrue(EXECUTION.validate_scenarios(self.parity, self.evidence, self.manifest))

    def test_device_label_cannot_promote_a_contract_execution(self) -> None:
        case, _ = self.make_case()
        case["execution_kind"] = "device_observed"
        self.assertTrue(self.errors(case, kind="device"))

    def test_renamed_regex_source_is_not_an_execution_log(self) -> None:
        case, _ = self.make_case()
        fake_log = self.artifacts / "pretend-execution.json"
        fake_log.write_text("assert.match(source, /official_choice/);\n", encoding="utf-8")
        case["execution"] = self.record(fake_log)
        self.assertTrue(self.errors(case))

    def test_valid_device_observation_requires_exact_foreground_bundle(self) -> None:
        case, raw = self.make_case(device=True)
        self.assertEqual(self.errors(case, kind="device"), [])
        raw["device"]["foreground_bundle"] = "another.application"
        self.rewrite(case, raw)
        self.assertTrue(self.errors(case, kind="device"))

    def test_unknown_application_identity_blocks_before_device_pass(self) -> None:
        case, _ = self.make_case(device=True)
        self.manifest["application"]["bundle_name"] = "unknown"
        self.assertTrue(self.errors(case, kind="device"))

    def test_stale_snapshot_package_executor_and_failed_exit_are_rejected(self) -> None:
        mutations = [lambda raw: raw.update(source_snapshot={**self.snapshot, "head": "d" * 40}),
                     lambda raw: raw.update(hap_sha256="d" * 64),
                     lambda raw: raw["session"].update(exit_code=7),
                     lambda raw: raw["session"]["executor"].update(sha256="d" * 64)]
        for mutate in mutations:
            case, raw = self.make_case()
            mutate(raw)
            self.rewrite(case, raw)
            self.assertTrue(self.errors(case))

    def test_partial_actions_or_assertions_cannot_pass(self) -> None:
        for field in ("actions", "assertions"):
            case, raw = self.make_case()
            raw[field] = []
            self.rewrite(case, raw)
            self.assertTrue(self.errors(case))

    def test_case_can_cover_multiple_acceptance_ids_but_cannot_omit_one(self) -> None:
        case, raw = self.make_case("S-PAGE2")
        self.assertEqual(self.errors(case), [])
        raw["acceptance_ids"] = raw["acceptance_ids"][:1]
        self.rewrite(case, raw)
        self.assertTrue(self.errors(case))

    def test_functional_acceptance_cannot_borrow_another_scenario_pass(self) -> None:
        case, raw = self.make_case()
        case["id"] = "AC-CACHED"
        case["acceptance_ids"] = ["AC-CACHED"]
        raw["case_ids"].append("AC-CACHED")
        self.rewrite(case, raw)
        self.assertTrue(self.errors(case))

    def test_multiple_functional_cases_can_execute_different_scenarios_for_one_acceptance(self) -> None:
        cases = []
        assertions = []
        for index, sid in enumerate(("S-FIRST", "S-CACHED"), 1):
            scenario = self.scenario(sid)
            scenario["acceptance_ids"] = ["AC-FIRST"]
            case, raw = self.make_case(sid)
            case["id"] = f"FC-{index}"
            raw["case_ids"].append(case["id"])
            self.rewrite(case, raw)
            self.assertEqual(self.errors(case), [])
            cases.append(case)
            assertions.extend(item["id"] for item in scenario["assertions"])
        report = {"schema_version": 1, "record_type": "independent_review", "run_id": self.manifest["run_id"],
                  "source_snapshot": self.snapshot, "implementer_id": "implementer-agent", "reviewer_id": "review-agent",
                  "reviewed_at": "2026-09-06T01:01:00Z", "case_ids": [case["id"] for case in cases],
                  "assertion_ids": assertions, "case_evidence": [
                      {"case_id": case["id"], "scenario_id": case["scenario_id"], "execution_sha256": case["execution"]["sha256"],
                       "assertion_ids": [item["id"] for item in self.scenario(case["scenario_id"])["assertions"]],
                       "decision": "passed"} for case in cases], "findings": []}
        verification = {"build": self.build, "functional": {"cases": cases},
                        "independent_review": {"status": "passed", "report": self.save("multi-case-review.json", report)}}
        self.assertEqual(self.review_errors(verification), [])
        cases[1]["acceptance_ids"] = ["AC-NOT-OWNED"]
        self.assertTrue(self.review_errors(verification))

    def test_source_change_is_an_impact_signal_without_revoking_scenario_scope(self) -> None:
        Path(self.scenario()["source_files"][0]["path"]).write_text("class Entry { int updated; }\n", encoding="utf-8")
        self.assertEqual(EXECUTION.validate_scenarios(self.parity, self.evidence, self.manifest), [])

    def test_deleted_source_stays_an_impact_baseline_but_bad_hash_is_invalid(self) -> None:
        record = self.scenario()["source_files"][0]
        Path(record["path"]).unlink()
        self.assertEqual(EXECUTION.validate_scenarios(self.parity, self.evidence, self.manifest), [])
        record["sha256"] = "z" * 64
        self.assertTrue(EXECUTION.validate_scenarios(self.parity, self.evidence, self.manifest))

    def test_claimed_pass_does_not_override_observed_request_or_consumer_failure(self) -> None:
        for sid, mutation in (("S-FIRST", lambda data: data.update(official_request_count=0)),
                              ("S-PAGE2", lambda data: data["params"].update(pageSize=3)),
                              ("S-CONSUMER", lambda data: data["final_consumer"]["skt_ext"].update(token="old"))):
            case, raw = self.make_case(sid)
            observation_record = raw["assertions"][0]["observation"]
            observation = json.loads(Path(observation_record["path"]).read_text(encoding="utf-8"))
            mutation(observation["data"])
            observation["claimed_status"] = "passed"
            replacement = self.save(f"{sid}/{self.scenario(sid)['actions'][0]['id']}.json", observation)
            raw["actions"][0]["evidence"] = [replacement]
            for item in raw["assertions"]:
                item["observation"] = replacement
            self.rewrite(case, raw)
            self.assertIn("execution_assertion_failed", {code for code, _ in self.errors(case)})

    def test_action_observation_must_match_session_time_and_device(self) -> None:
        for changed in ({"session_id": "OTHER"}, {"observed_at": "2020-01-01T00:00:00Z"}, {"target": "OTHER"}):
            case, raw = self.make_case(device=True)
            record = raw["assertions"][0]["observation"]
            observation = json.loads(Path(record["path"]).read_text(encoding="utf-8"))
            observation.update(changed)
            replacement = self.save("S-FIRST/ACT-FIRST.json", observation)
            raw["actions"][0]["evidence"] = [replacement]
            for item in raw["assertions"]:
                item["observation"] = replacement
            self.rewrite(case, raw)
            self.assertTrue(self.errors(case, kind="device"))

    def test_artifact_symlink_outside_evidence_root_is_rejected(self) -> None:
        case, _ = self.make_case()
        external = self.root / "outside.json"
        external.write_bytes(Path(case["execution"]["path"]).read_bytes())
        link = self.artifacts / "escaped.json"
        try:
            link.symlink_to(external)
        except OSError as exc:
            self.skipTest(f"symlink unavailable in this environment: {exc}")
        case["execution"] = {"path": str(link), "sha256": self.record(external)["sha256"]}
        self.assertTrue(self.errors(case))

    def test_independent_review_is_bound_to_execution_and_distinct_actors(self) -> None:
        verification, report = self.review_fixture()
        self.assertEqual(self.review_errors(verification), [])
        report["reviewer_id"] = " IMPLEMENTER-AGENT "
        verification["independent_review"]["report"] = self.save("review.json", report)
        self.assertTrue(self.review_errors(verification))

    def test_independent_review_rejects_uncovered_assertions_and_stale_execution(self) -> None:
        for field in ("assertion_ids", "execution_sha256"):
            verification, report = self.review_fixture()
            if field == "assertion_ids":
                report["assertion_ids"] = report["assertion_ids"][:1]
            else:
                report["case_evidence"][0]["execution_sha256"] = "e" * 64
            verification["independent_review"]["report"] = self.save("review.json", report)
            self.assertTrue(self.review_errors(verification))

    def test_false_positive_cannot_replace_a_resolved_execution(self) -> None:
        for status in ("false_positive", "blocked", "failed", "resolved"):
            verification, report = self.review_fixture()
            report["findings"] = [{"id": "F-001", "scenario_id": "S-FIRST", "assertion_ids": ["AS-FIRST-REQUEST"], "status": status}]
            verification["independent_review"]["report"] = self.save("review.json", report)
            self.assertTrue(self.review_errors(verification), status)

    def test_resolved_finding_needs_current_reexecution_of_same_scenario(self) -> None:
        verification, report = self.review_fixture()
        case = verification["functional"]["cases"][0]
        report["findings"] = [{"id": "F-001", "scenario_id": "S-FIRST", "assertion_ids": ["AS-FIRST-REQUEST"],
                               "status": "resolved", "resolution": {"case_id": case["id"],
                               "execution_sha256": case["execution"]["sha256"], "basis": "Observed the required request in the current isolated regression execution"}}]
        verification["independent_review"]["report"] = self.save("review.json", report)
        self.assertEqual(self.review_errors(verification), [])


if __name__ == "__main__":
    unittest.main()
