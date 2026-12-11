# Current-package visual evidence

Read this contract when preparing an installation session, taking a visual
acceptance screenshot, normalizing its viewport, or approving component ROIs.
The implementation is `../scripts/harness_visual_provenance.py`.

## Produce the evidence chain

1. Complete the build and record the full HAP/HSP package set. Each package must
   have an existing absolute path and its current SHA-256. The primary build hash
   must occur in the package set.
2. With explicit device-installation authorization, call `install_session` with
   the exact device target, package records, application bundle and a new output
   directory. Pass `source_snapshot` and `build_artifact_sha256` as keyword
   arguments. Save the returned entry in `verification.install_sessions`.
   Completion means status `passed`, a successful install log, and the requested
   bundle observed by `bm dump -n`; exit zero alone is insufficient.
3. Navigate to the approved UI state. Call `capture_session` with that installation
   entry, the same target/tool, state ID, a new image path and the same build and
   source bindings. Save its returned entry in `verification.captures`.
   Completion means the expected bundle was explicitly foreground both before
   and after `snapshot_display` plus `file recv`, and the raw image and separate
   capture receipt exist with matching hashes.
4. If normalization is needed, call `derive_image(capture_entry, operations,
   output)` and pass its entire returned image record to visual validation. Crop
   and resize are the only supported operations. Completion means recomputing
   those operations from the registered raw image produces the exact output
   SHA-256, including deterministic PNG encoding.
5. Run `validate_capture` before creating or accepting a comparison report. Bind
   that report to the returned image record, including any `provenance` object.
   Completion means no provenance issues, followed separately by component and
   full-image comparison results. A successful capture is not a visual PASS.

The pure validators execute no device commands and change no files. The explicit
installation/capture producers execute `hdc` without a shell and persist command
argv, exit code, start/completion times, log file hashes and tool hash. Installation
does not launch the application or uninstall existing packages. An installation
failure remains a failed receipt; investigate its saved logs before retrying with
a new output directory.

Call `validate_install(session, manifest, verification, current_snapshot)` as the
read-only capture preflight. It also binds the installation's bundle to
`manifest.application.bundle_name` and the package to a currently successful build.
Captures cannot reuse a superseded installation session from the same device.
The main comparison/review gate also checks the capture target against the
hash-bound raw device executions. A global device environment cannot describe
device B while the screenshot came from device A. Mixed-target evidence needs
separately scoped environments; matching environment hashes alone is insufficient.

## Receipt identity

An installation entry contains `id`, `packages`, `target`, `bundle`, `hdc`,
`source_snapshot`, `build_artifact_sha256`, `commands`, `completed_at`, `status`
and a `receipt` file record. Its commands are `targets`, `install`, and `bundle`.
The package set must equal `verification.package_set.packages` when present.

A capture entry additionally identifies `installation_session_id`, `state_id`,
`image`, `image_size`, `remote_path` and `captured_at`. Its commands are
`foreground_before`, `snapshot`, `recv`, and `foreground_after`. A raw image must
resolve to exactly one ledger capture; a derived image identifies it by
`provenance.capture_id`. All visual receipt/log/image paths remain under the run's
`artifact_root`. The hdc binary and original build packages retain their own
absolute hashed paths.

Ledger fields must equal their separately stored receipt JSON. Changing a build
hash on a historical image, copying receipt metadata, altering a received image,
or pointing a derived image to another raw capture does not satisfy validation.
Commands must address the same device and expected paths, and capture commands
must follow installation in timestamp order.

Foreground parsing accepts explicit bundle/foreground pairs in JSON, or a bundle
and foreground state in one `aa dump -a` ability block. An installed bundle name
alone, a background entry next to another foreground app, and unknown dump formats
remain blocked. Real-device format compatibility has not been established by the
offline mock tests; retain the raw dump and add a reviewed parser fixture before
supporting an unrecognized format.

## Reviewed component contract

The approved UI state contains `components`. Each entry has:

- `id`, integer-pixel `bounds: {x,y,width,height}`, `source_locator` in
  `path#symbol` form, and `critical` (defaults to true).
- `assertions: [{id, kind, ...}]`, the assertions required for that component.

Each `required_rois` entry retains its pixel geometry plus `component_id` and
`assertion_ids`. The main engine must preserve those fields when normalizing a
regions file. Inventory review must account for every important visible component
and derive bounds from the source/render chain and baseline. The validator cannot
discover deliberately omitted components or independently prove a source locator.

`validate_components(regions_state, ui_state, baseline_path)` checks that each
critical assertion is covered, each ROI overlaps at least 80% of its component in
both directions, required ROIs are unmasked, distinct components do not reuse
identical or near-identical ROI geometry, and critical samples contain visible
pixel variation. The ratios are dimension independent: a tiny background strip
cannot represent a large card, and a whole-screen ROI cannot represent its title.
Flat samples must include the component's visible boundary rather than merely
renaming empty background as a semantic test.

`compare_components(regions_state, ui_state, baseline_path, capture_path)` then
recomputes actual per-component evidence:

- `pixel_match`: normalized RGB mean absolute error, maximum 0.12; a stricter
  `maximum_normalized_mae` may be supplied.
- `edge_match`: difference in horizontal/vertical grayscale gradients relative
  to total baseline edge magnitude, maximum 0.10; a stricter
  `maximum_relative_edge_error` may be supplied.
- `presence`: observed pixel variation must retain at least half the baseline
  variation. This verifies visible content, not its identity or meaning.

Use separately bounded title, label, child-image and boundary components when
those distinctions matter. Tests include deleted titles, a removed child image
and an added title bar; the metrics are not a universal semantic UI detector.
Dynamic imagery may require fixed fixtures or dedicated boundary components.
OCR, language meaning, interaction semantics and unsupported assertion kinds
remain `unresolved`, even if input JSON claims `passed`. Independent evidence or
an explicitly accepted deviation is required to resolve them outside this module.

These receipts establish local integrity and reproducibility of recorded evidence.
They do not attest hardware identity against someone able to forge every log,
timestamp and ledger entry. Human approval must retain that boundary and must not
turn an unresolved assertion into an automatic pixel PASS.
