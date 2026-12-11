# Atomic scenarios and execution evidence

## Explicit human test exclusions

`parity.test_exclusions` optionally references immutable, artifact-root decision JSON files.
Each decision uses `schema_version: 1`, `record_type: harness_test_exclusion`, current `run_id`,
`scenario_id`, complete `original_contract`, `excluded_action_ids`, `reviewer_kind: human`,
`reviewer`, timezone-aware `approved_at`, `basis`, `approval_reference` and hash-bound `approval_evidence`.
The current scenario must exactly equal the original contract minus only those actions and their assertions,
leaving at least one action and assertion. Business scope and UI approvals are not broadened; excluded tests
remain explicitly untested, never passed. Agents must not manufacture these decisions.

An optional `previous_parity` file reference allows consumers to verify code-review reuse: all other ledger
fields must be identical, except fixture preparation in the affected scenarios. Source and other review-input
hashes remain mandatory. Malformed, stale, cross-run, duplicate or broadened exclusions fail validation.

`scripts/harness_execution.py` contains read-only validators. It never launches a
tool, approves a migration, or upgrades historical artifacts. The main engine
negotiates this contract using `manifest.harness_quality_version=1`.

## Scenario contract

`template()` returns `{execution_contract_version: 1, scenarios: []}` for parity.
Each `parity.scenarios[]` contains:

- Unique `id`, existing `parity_ids`, `acceptance_ids`, `source_evidence_ids`.
- Explicit `preconditions`, including entry route, startup/cache state and switch
  state when they affect behavior.
- `actions: [{id, kind, target}]` and `assertions: [{id, action_id, type,
  observation_kind, selector, expected}]`. Assertion ids are unique across the run.
- `required_execution_kind: device_observed | contract_executed`.
- `fixture: {id, status: ready | blocked | missing, reason?, artifact: {path,
  sha256}}`. The artifact is schema 1 `record_type=harness_fixture` JSON with the
  same `fixture_id`, `status=ready`, and a `data` object.
- `source_files: [{path, sha256}]` for impact analysis and optional
  `mandatory_regression: true`. Without a usable mapping, retesting remains
  conservative; a guessed mapping must not omit regressions.
  These records preserve the impact baseline: later source edits or deletions
  require retesting, not renewed scope approval. Source evidence itself remains
  subject to its separate path and provenance checks.

`validate_scenarios(parity, evidence, manifest)` checks the scenario contract and
coverage of every non-deferred acceptance id. A scenario may cover several ids.
An explicitly all-deferred scope may keep an empty scenario list; that permits
scope analysis only and does not constitute executed acceptance or delivery.
Unavailable fixtures can be described during planning. Before executing,
`fixture_readiness(scenario, manifest)` must return no issues: a `ready` label
alone does not satisfy readiness. Its file must exist inside `artifact_root`, have
the expected hash and identity, and contain the required fixture data.

## Raw execution and observations

A device/functional case binds `scenario_id`, `execution_kind` and
`execution: {path, sha256}`. The execution file is schema 1
`record_type=harness_execution` JSON containing:

- `run_id`, `scenario_id`, `case_ids`, exact scenario `acceptance_ids`,
  `execution_kind`, `status=passed`, `source_snapshot`, `hap_sha256`.
- `fixture: {id, sha256}` matching the ready fixture.
- `session: {id, executor: {path, sha256}, argv, cwd, exit_code, started_at,
  finished_at}`. The first argv element resolves to the executable. Exit code must
  be the integer zero. Timestamps include a timezone and delimit observations.
- For device execution: `device: {target, bundle_name, foreground_bundle}`.
  The bundle must match `manifest.application.bundle_name`; an unresolved app name
  blocks device evidence. If the manifest selects a target, that target must match.
- Exact `actions: [{id, target, status: completed, evidence: [{path, sha256}]}]`.
- Exact `assertions: [{id, observation: {path, sha256}}]`.

Each observation file must be schema 1
`record_type=harness_action_observation` JSON, bind `session_id`, `scenario_id`,
`action_id`, `observed_at`, `kind`, and a structured `data` object. Device
observations additionally bind the matching `target` and `foreground_bundle`.
The file must occur in its action's evidence list. Supported observation kinds
are `ui_snapshot`, `network_exchange`, `consumer_event`, and `contract_result`;
the last cannot satisfy device execution.

The validator reads actual values from `data` using a dotted `selector` (numeric
segments address list indices). It computes `equals`, `not_equals`, `contains`,
`count_equals`, `distinct_count`, `exists`, `json_valid`, or dictionary `subset`
against the declared expected value. It does not trust a self-reported assertion
`passed`, derive behavior from a regular expression match, or accept a source file
renamed as an execution log. Missing actions, assertions, or observations fail.
Every action's evidence is validated, including actions that have no assertion
attached; an arbitrary file path cannot stand in for an observed action.

`validate_case(case, scenarios, manifest, build, current_snapshot, kind)` returns
issues. Use `kind=device` for device cases; it always requires `device_observed`.
For functional cases use `kind=functional`; the scenario's explicit required kind
applies. The raw `case_ids` can bind one device id and multiple acceptance ids to
the same observed execution without dropping individual assertions.
Functional case ids identify unique executions; `acceptance_ids` explicitly names
a nonempty subset owned by that scenario. If omitted, the legacy `[case.id]`
mapping applies. This permits separate startup/cache cases for the same business
acceptance id. Device case `acceptance_ids` must contain the scenario's exact acceptance set. The main
engine additionally requires every atomic scenario, including multiple scenarios
for one acceptance id, to have a successful current execution.
The main engine requires `device_case_id` when a functional case claims a
`device_observed` scenario. An explicitly `contract_executed` functional case may
omit that link; it does not remove the run's separate device or visual gates.
If every scenario is contract_executed, the overall device smoke must still cover
the non-deferred acceptances with actual device observations. A contract_result
cannot become a device observation: plan a separate device_observed smoke
scenario before scope approval when a pure contract's assertions cannot run on a
device. The agent prepares that inventory, not an additional user questionnaire.

These checks establish internal evidence consistency, not cryptographic proof of
an untrusted executor's honesty. Executors must persist their raw observations at
execution time. Hand-authoring observations is only suitable for validator unit
tests and must never be reported as application/device verification.

## Independent review

`verification.independent_review={status: passed, report: {path, sha256}}` binds a
schema 1 `record_type=independent_review` report containing distinct
`implementer_id`/`reviewer_id`, `run_id`, `source_snapshot`, `reviewed_at`, exact
`case_ids` and `assertion_ids`, plus
`case_evidence: [{case_id, scenario_id, execution_sha256, assertion_ids, decision}]`.
If the manifest records `implementation_actor_id`, it must match the report.
Persist this section through `record-functional --section independent-review`
using the same append-only operation journal as other machine evidence.

The reviewer must independently inspect every bound execution and assertion.
`findings` is an explicit list of `{id, scenario_id, assertion_ids, status}`.
Statuses are only `resolved`, `blocked`, or `failed`. A resolved finding also needs
`resolution: {case_id, execution_sha256, basis}` pointing to a verified current
execution of that scenario. `false_positive` cannot replace missing data, an
unvisited entry path, or an unverified assertion. Blocked/failed findings keep
review incomplete. Merely changing the reviewer name does not constitute review.

`validate_independent_review(verification, parity, manifest, current_snapshot)`
checks the report and revalidates the executions it claims to approve. Every
public validator returns `list[tuple[str, str]]`; an empty list means its checks
passed, not that the overall migration is delivery ready.

## Reuse and continuation

Use the read-only `status/resume` recovery plan before scheduling device work.
Inspect each scenario's current execution, fixture, package and source bindings;
reuse valid evidence rather than cold-starting the same scenario again merely to
refresh a progress report. One real action can supply device, functional and
capture evidence when every required observation and binding is present. Keep
atomic scenario identities and assertions intact; grouping execution does not
waive any case.

The recovery plan's per-item retest suggestions are not permission to carry old
executions across packages. Source changes require a new build and verification
on its package according to the affected behavior and mandatory regressions.
Unknown impact remains conservative. Never rewrite an old `source_snapshot`,
`hap_sha256`, timestamp or observation to make it appear to describe the new
package. Documentation-only changes do not by themselves require rerunning
business scenarios whose complete evidence bindings are still valid. Explicitly
audited full four-module engine releases may be compatible, subject to current
source/package/log/image validation; unknown fingerprints remain stale. Keep
all original receipt hashes intact.

Read [acceptance-continuation.md](acceptance-continuation.md) when resuming or
planning acceptance. A `continuation.can_end_turn=false` result means to keep
working on authorized next steps, not to issue a final status and stop. These
read-only commands do not schedule background work or wake an ended conversation.
Human visual acceptance, including `accepted_with_differences`, cannot replace
business execution, missing observations, security checks or independent review.

## Offline example boundary

`tests/fixtures/official-recommend/` contains sanitized, synthetic validator
examples for startup/cache/switch branches, asynchronous previews, optional data,
preview versus category requests, page two, final consumers and JSON merging.
Its app identity, request parameters and expected merge precedence are local to
that fixture. They are not global migration defaults and are not real-device or
production migration evidence.
