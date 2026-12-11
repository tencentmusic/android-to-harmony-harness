"""Controlled installation/capture receipts and component-level visual checks.

Validation only reads local evidence. Device actions occur solely in the two
explicit producers; callers must obtain authorization before invoking them.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import subprocess
import uuid
import zipfile


PROVENANCE_VERSION = 1
COMPONENT_COVERAGE = 0.80
PIXEL_LIMIT = 0.12
EDGE_LIMIT = 0.10
VISUAL_LIMITATIONS = [
    "Pixel and edge checks verify the approved component geometry and appearance, not business meaning or OCR text.",
    "Component inventory and source locators require independent source review; omitted components cannot be inferred from pixels.",
    "Local receipts bind recorded commands and files; they are not hardware attestation against a party able to forge the whole ledger.",
]


class ProvenanceError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _need(condition, code, message):
    if not condition:
        raise ProvenanceError(code, message)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else hashlib.sha256(stream.read()).hexdigest()


def _record(path):
    path = Path(path).resolve(strict=True)
    return {"path": str(path), "sha256": _sha(path)}


def _identity(record):
    return (str(Path(str(record["path"])).resolve()), record["sha256"])


def _file(record, root=None):
    _need(isinstance(record, dict) and isinstance(record.get("path"), str), "visual_file_invalid", "Evidence needs a file path and SHA-256")
    path = Path(record["path"])
    _need(path.is_absolute(), "visual_file_invalid", "Evidence paths must be absolute")
    path = path.resolve(strict=True)
    if root is not None:
        root = Path(root).resolve(strict=True)
        _need(root in path.parents, "visual_file_outside_artifacts", "Visual evidence must remain within artifact_root")
    _need(path.is_file() and _sha(path) == record.get("sha256"), "visual_file_hash_mismatch", "Evidence file is missing or its SHA-256 changed")
    return path


def _write_json(path, value):
    with Path(path).open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, sort_keys=True, indent=2)
        stream.write("\n")


def _persist(payload, path):
    _write_json(path, payload)
    return {**payload, "receipt": _record(path)}


def _bound_receipt(entry, root):
    _need(isinstance(entry, dict), "visual_receipt_missing", "A producer receipt is required")
    path = _file(entry.get("receipt"), root)
    payload = json.loads(path.read_text(encoding="utf-8"))
    _need(payload == {key: value for key, value in entry.items() if key != "receipt"},
          "visual_receipt_mismatch", "Ledger metadata differs from the immutable producer receipt")
    return payload


def _time(value):
    _need(isinstance(value, str), "visual_timestamp_invalid", "Evidence timestamps must be timezone-aware ISO-8601")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    _need(result.tzinfo is not None, "visual_timestamp_invalid", "Evidence timestamp lacks a timezone")
    return result


def _same_snapshot(left, right):
    keys = ("root", "branch", "head", "worktree_fingerprint")
    return isinstance(left, dict) and isinstance(right, dict) and all(
        isinstance(left.get(key), str) and bool(left[key]) and left[key] == right.get(key) for key in keys
    )


def _bundle(value):
    _need(isinstance(value, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+", value),
          "visual_bundle_invalid", "An exact application bundle name is required")
    return value


def _json_objects(value):
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _json_objects(item)
    elif isinstance(value, list):
        for item in value:
            yield from _json_objects(item)


def _bundle_observed(text, bundle):
    # bm can print a short heading before its JSON object.
    start = text.find("{")
    if start < 0:
        return False
    try:
        payload, _ = json.JSONDecoder().raw_decode(text[start:])
    except (ValueError, TypeError):
        return False
    return any(obj.get(key) == bundle for obj in _json_objects(payload) for key in ("bundleName", "bundle_name", "name"))


def _foreground_observed(text, bundle):
    try:
        payload = json.loads(text)
    except ValueError:
        payload = None
    for obj in _json_objects(payload):
        if any(obj.get(key) == bundle for key in ("bundleName", "bundle_name", "bundle")):
            if obj.get("foreground") is True or str(obj.get("state", "")).upper() in {"FOREGROUND", "STATE_FOREGROUND"}:
                return True
    # Accept a bundle/state pair in one aa ability block, never a bundle name
    # anywhere in a multi-application dump followed by an unrelated foreground.
    pattern = re.compile(r"(?:bundleName|bundle name|bundle_name)\s*[:=]?\s*[\[\"']?([A-Za-z0-9_.]+)", re.I)
    lines = text.splitlines()
    for index, line in enumerate(lines):
        match = pattern.search(line)
        if not match or match.group(1) != bundle:
            continue
        for candidate in lines[index:index + 7]:
            next_bundle = pattern.search(candidate)
            if next_bundle and next_bundle.group(1) != bundle:
                break
            if re.search(r"\bstate\s*[:=]?\s*[\[#]?\s*(?:STATE_)?FOREGROUND\b", candidate, re.I):
                return True
    return False


def _hdc(value):
    path = Path(value).expanduser().resolve(strict=True)
    _need(path.is_file() and path.name.lower() in {"hdc", "hdc.exe"} and os.access(path, os.X_OK), "visual_hdc_invalid", "hdc must resolve to an executable named hdc or hdc.exe")
    return path


def _run_command(argv, log_path):
    started = _now()
    try:
        result = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                check=False, text=True, timeout=60, encoding="utf-8", errors="replace")
        code, output = result.returncode, result.stdout or ""
    except (OSError, subprocess.TimeoutExpired) as exc:
        code, output = -1, str(exc)
    with Path(log_path).open("x", encoding="utf-8") as stream:
        stream.write(output)
    return {"argv": argv, "exit_code": code, "started_at": started, "completed_at": _now(), "log": _record(log_path)}


def _command_output(command, expected, root):
    _need(isinstance(command, dict) and command.get("argv") == expected,
          "visual_command_mismatch", "Recorded command does not match the explicit device, tool, or artifacts")
    _need(command.get("exit_code") == 0, "visual_command_failed", "A provenance command failed or timed out")
    _need(_time(command["started_at"]) <= _time(command["completed_at"]), "visual_timestamp_invalid", "Command completion precedes its start")
    return _file(command.get("log"), root).read_text(encoding="utf-8")


def install_session(hdc, target, packages, bundle, output, *, source_snapshot, build_artifact_sha256):
    """Explicitly install a package set; save success or failure with command logs.

    output is a new directory. No app is launched and no package is uninstalled.
    packages is the reviewed list of {path, sha256} records, including HSPs.
    """
    hdc = _hdc(hdc)
    bundle = _bundle(bundle)
    _need(isinstance(target, str) and target.strip() == target and bool(target), "visual_target_missing", "Select an explicit device target")
    _need(isinstance(packages, list) and bool(packages), "visual_package_set_missing", "Installation needs the complete package set")
    package_records = []
    for package in packages:
        path = _file(package)
        _need(path.suffix.lower() in {".hap", ".hsp", ".app"} and zipfile.is_zipfile(path), "visual_package_invalid", "Installation packages must be actual ZIP-based Harmony packages")
        package_records.append(_record(path))
    _need(len({_identity(p) for p in package_records}) == len(package_records), "visual_package_duplicate", "Installation package records must be unique")
    _need(build_artifact_sha256 in {p["sha256"] for p in package_records}, "visual_install_build_mismatch", "The current build artifact must be among the installed packages")
    _need(_same_snapshot(source_snapshot, source_snapshot), "visual_install_snapshot_missing", "Installation must bind the complete build source snapshot")
    directory = Path(output).expanduser().resolve()
    directory.mkdir(parents=True, exist_ok=False)
    commands = {}
    commands["targets"] = _run_command([str(hdc), "list", "targets"], directory / "targets.log")
    targets_text = Path(commands["targets"]["log"]["path"]).read_text(encoding="utf-8")
    connected = {line.split()[0] for line in targets_text.splitlines() if line.split()}
    ready = commands["targets"]["exit_code"] == 0 and target in connected
    if ready:
        commands["install"] = _run_command([str(hdc), "-t", target, "install", "-r", *[p["path"] for p in package_records]], directory / "install.log")
        install_text = Path(commands["install"]["log"]["path"]).read_text(encoding="utf-8")
        ready = commands["install"]["exit_code"] == 0 and bool(re.search(r"\b(?:success(?:ful(?:ly)?)?)\b", install_text, re.I)) and not re.search(r"\b(?:failed|failure|error)\b", install_text, re.I)
    if ready:
        commands["bundle"] = _run_command([str(hdc), "-t", target, "shell", "bm", "dump", "-n", bundle], directory / "bundle.log")
        ready = commands["bundle"]["exit_code"] == 0 and _bundle_observed(Path(commands["bundle"]["log"]["path"]).read_text(encoding="utf-8"), bundle)
    return _persist({
        "schema_version": PROVENANCE_VERSION, "id": "install-" + uuid.uuid4().hex,
        "runner": "migration_harness.install-session", "status": "passed" if ready else "failed",
        "target": target, "bundle": bundle, "hdc": _record(hdc), "packages": package_records,
        "source_snapshot": source_snapshot, "build_artifact_sha256": build_artifact_sha256,
        "commands": commands, "completed_at": _now(),
    }, directory / "installation.json")


def package_bundle(package):
    """Read the current primary HAP identity, never infer it from an Android ID."""
    path = _file(package)
    with zipfile.ZipFile(path) as archive:
        entry = archive.getinfo("module.json")
        _need(entry.file_size <= 2 * 1024 * 1024, "visual_package_identity_invalid", "Package module.json is too large")
        data = json.loads(archive.read(entry))
    return _bundle(data.get("app", {}).get("bundleName"))


def reconcile_install(session, manifest, verification, current_snapshot, output):
    """Recheck an installed package after identity correction; never rerun install."""
    root = manifest["artifact_root"]
    _bound_receipt(session, root)
    bundle = _bundle(manifest.get("application", {}).get("bundle_name"))
    primary = next((p for p in session.get("packages", []) if p.get("sha256") == verification.get("build", {}).get("artifact_sha256")), None)
    _need(primary is not None and package_bundle(primary) == bundle,
          "visual_package_identity_mismatch", "Corrected application must match the current built package")
    hdc, target = str(_hdc(_file(session.get("hdc")))), session["target"]
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    command = _run_command([hdc, "-t", target, "shell", "bm", "dump", "-n", bundle], output / "bundle.log")
    candidate = {**session, "id": "install-" + uuid.uuid4().hex, "bundle": bundle, "status": "passed",
                 "commands": {**session["commands"], "bundle": command}, "completed_at": _now(),
                 "reconciled_from": session["receipt"]}
    candidate.pop("receipt", None)
    _validate_install(candidate, manifest, verification, current_snapshot, check_receipt=False)
    return _persist(candidate, output / "installation.json")


def _validate_install(session, manifest, verification, current_snapshot, *, check_receipt=True):
    root = manifest["artifact_root"]
    if check_receipt:
        _bound_receipt(session, root)
    _need(session.get("schema_version") == PROVENANCE_VERSION and session.get("status") == "passed",
          "visual_installation_unverified", "A successful controlled installation session is required")
    hdc = str(_file(session.get("hdc")))
    target, bundle = session.get("target"), _bundle(session.get("bundle"))
    _need(bundle == manifest.get("application", {}).get("bundle_name"),
          "visual_install_application_mismatch", "Installed bundle must be the application's reviewed bundle_name")
    _need(isinstance(target, str) and bool(target), "visual_target_missing", "Installation has no device target")
    packages = session.get("packages")
    _need(isinstance(packages, list) and bool(packages), "visual_package_set_missing", "Installation package set is missing")
    for record in packages:
        path = _file(record)
        _need(path.suffix.lower() in {".hap", ".hsp", ".app"} and zipfile.is_zipfile(path), "visual_package_invalid", "Recorded installation input is not a Harmony package")
    _need(len({_identity(p) for p in packages}) == len(packages), "visual_package_duplicate", "Installation repeats package records")
    build = verification.get("build", {})
    _need(build.get("status") == "passed", "visual_install_build_unverified", "Visual installation needs a successful current build")
    _need(session.get("build_artifact_sha256") == build.get("artifact_sha256") and build.get("artifact_sha256") in {p["sha256"] for p in packages},
          "visual_install_build_mismatch", "Installation did not install the current build")
    package_set = verification.get("package_set", {}).get("packages")
    if package_set:
        _need({_identity(p) for p in package_set} == {_identity(p) for p in packages}, "visual_install_package_set_mismatch", "Installed HAP/HSP collection differs from the recorded package set")
    _need(_same_snapshot(session.get("source_snapshot"), current_snapshot) and _same_snapshot(build.get("source_snapshot"), current_snapshot),
          "visual_install_snapshot_stale", "Installation is bound to an older source snapshot")
    commands = session.get("commands", {})
    targets = _command_output(commands.get("targets"), [hdc, "list", "targets"], root)
    _need(target in {line.split()[0] for line in targets.splitlines() if line.split()}, "visual_target_not_observed", "Device target was not observed before installation")
    output = _command_output(commands.get("install"), [hdc, "-t", target, "install", "-r", *[p["path"] for p in packages]], root)
    _need(bool(re.search(r"\bsuccess(?:ful(?:ly)?)?\b", output, re.I)) and not re.search(r"\b(?:failed|failure|error)\b", output, re.I),
          "visual_install_success_missing", "Install log does not establish successful installation")
    output = _command_output(commands.get("bundle"), [hdc, "-t", target, "shell", "bm", "dump", "-n", bundle], root)
    _need(_bundle_observed(output, bundle), "visual_bundle_not_observed", "The expected installed bundle was not observed in bm output")
    previous = None
    for name in ("targets", "install", "bundle"):
        command = commands[name]
        _need(previous is None or previous <= _time(command["started_at"]), "visual_command_order_invalid", "Installation command order is invalid")
        previous = _time(command["completed_at"])
    _need(previous <= _time(session["completed_at"]), "visual_timestamp_invalid", "Installation receipt precedes its commands")


def validate_install(session, manifest, verification, current_snapshot):
    """Read-only preflight for capture-screen; failure never triggers installation."""
    try:
        _validate_install(session, manifest, verification, current_snapshot)
        return []
    except (ProvenanceError, OSError, ValueError, TypeError, KeyError, ImportError) as exc:
        return [(getattr(exc, "code", "visual_provenance_invalid"), str(exc))]


def capture_session(hdc, target, state_id, installation_session, output, *, source_snapshot, build_artifact_sha256):
    """Capture after navigation, with foreground observations bracketing capture."""
    hdc = _hdc(hdc)
    session = installation_session
    _need(session.get("status") == "passed" and session.get("target") == target and session.get("hdc") == _record(hdc),
          "visual_installation_unverified", "Capture must use the installation session's device and hdc")
    _need(_same_snapshot(session.get("source_snapshot"), source_snapshot) and session.get("build_artifact_sha256") == build_artifact_sha256,
          "visual_install_build_mismatch", "Capture installation is stale")
    bundle = _bundle(session["bundle"])
    _need(isinstance(state_id, str) and bool(state_id.strip()), "visual_capture_state_missing", "A capture state is required")
    path = Path(output).expanduser().resolve()
    _need(not path.exists(), "visual_output_exists", "Capture output must be new")
    path.parent.mkdir(parents=True, exist_ok=True)
    capture_id = "capture-" + uuid.uuid4().hex
    commands = {}
    def command(name, argv):
        item = _run_command(argv, path.parent / (capture_id + "." + name + ".log"))
        commands[name] = item
        _need(item["exit_code"] == 0, "visual_command_failed", f"Capture command failed: {name}")
        return Path(item["log"]["path"]).read_text(encoding="utf-8")
    foreground_argv = [str(hdc), "-t", target, "shell", "aa", "dump", "-a"]
    before = command("foreground_before", foreground_argv)
    _need(_foreground_observed(before, bundle), "visual_foreground_unverified", "The expected app must be in the foreground before capture")
    snapshot = command("snapshot", [str(hdc), "-t", target, "shell", "snapshot_display"])
    remote_paths = re.findall(r"(/[^\s'\"]+\.(?:png|jpe?g))", snapshot, re.I)
    _need(bool(remote_paths), "visual_remote_capture_missing", "snapshot_display did not report a device image path")
    remote = remote_paths[-1]
    command("recv", [str(hdc), "-t", target, "file", "recv", remote, str(path)])
    after = command("foreground_after", foreground_argv)
    _need(_foreground_observed(after, bundle), "visual_foreground_unverified", "The expected app must remain foreground after capture")
    with _image(path) as frame:
        size = list(frame.size)
    return _persist({
        "schema_version": 2, "id": capture_id, "runner": "migration_harness.capture-screen",
        "state_id": state_id, "installation_session_id": session["id"],
        "target": target, "bundle": bundle, "hdc": _record(hdc), "remote_path": remote,
        "source_snapshot": source_snapshot, "build_artifact_sha256": build_artifact_sha256,
        "image": _record(path), "image_size": size, "commands": commands, "captured_at": _now(),
    }, path.with_suffix(path.suffix + ".capture.json"))


def _image(path):
    from PIL import Image
    image = Image.open(path)
    image.load()
    _need(image.format in {"PNG", "JPEG"}, "visual_image_invalid", "Evidence must decode as PNG or JPEG")
    return image


def _transform(raw_path, operations):
    from PIL import Image
    _need(isinstance(operations, list) and 1 <= len(operations) <= 4, "visual_transform_invalid", "Derived images need one to four explicit crop/resize operations")
    with _image(raw_path) as source:
        image = source.convert("RGB")
    for operation in operations:
        _need(isinstance(operation, dict), "visual_transform_invalid", "Transform must be an object")
        name = operation.get("op")
        if name == "crop":
            _need(set(operation) == {"op", "x", "y", "width", "height"}, "visual_transform_invalid", "Crop only accepts its pixel rectangle")
            rect = _rect(operation, *image.size)
            image = image.crop((rect[0], rect[1], rect[0] + rect[2], rect[1] + rect[3]))
        elif name == "resize":
            _need(set(operation) == {"op", "width", "height", "resample"}, "visual_transform_invalid", "Resize needs width, height and a named resampling filter")
            width, height = operation.get("width"), operation.get("height")
            _need(all(isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in (width, height)) and width * height <= 40_000_000,
                  "visual_transform_invalid", "Resize output dimensions are invalid")
            filters = {"nearest": Image.Resampling.NEAREST, "bilinear": Image.Resampling.BILINEAR,
                       "bicubic": Image.Resampling.BICUBIC, "lanczos": Image.Resampling.LANCZOS}
            _need(operation.get("resample") in filters, "visual_transform_invalid", "Resize filter is outside the allowlist")
            image = image.resize((width, height), filters[operation["resample"]])
        else:
            raise ProvenanceError("visual_transform_not_allowed", "Only crop and resize are controlled transforms")
    stream = io.BytesIO()
    image.save(stream, format="PNG", optimize=False, compress_level=9)
    return stream.getvalue()


def derive_image(capture_entry, operations, output):
    """Create a deterministic PNG whose provenance names a recorded raw capture."""
    raw = _file(capture_entry.get("image"))
    _need(isinstance(capture_entry.get("id"), str), "visual_capture_unregistered", "A recorded raw capture ID is required")
    path = Path(output).expanduser().resolve()
    _need(path.suffix.lower() == ".png", "visual_transform_invalid", "Derived output must be PNG")
    content = _transform(raw, operations)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(content)
    return {**_record(path), "provenance": {"capture_id": capture_entry["id"], "operations": operations}}


def validate_capture(image_record, state_id, manifest, verification, current_snapshot):
    """Return issues without mutating evidence or executing a device command."""
    try:
        root = manifest["artifact_root"]
        path = _file(image_record, root)
        with _image(path):
            pass
        captures = verification.get("captures", [])
        provenance = image_record.get("provenance")
        if provenance is not None:
            _need(isinstance(provenance, dict), "visual_transform_invalid", "Capture provenance must be an object")
            candidates = [entry for entry in captures if isinstance(entry, dict) and entry.get("id") == provenance.get("capture_id")]
        else:
            candidates = [entry for entry in captures if isinstance(entry, dict) and isinstance(entry.get("image"), dict) and _identity(entry["image"]) == _identity(image_record)]
        _need(len(candidates) == 1, "visual_capture_unregistered", "Image must identify exactly one recorded device capture")
        capture = candidates[0]
        _bound_receipt(capture, root)
        _need(capture.get("schema_version") == 2 and capture.get("state_id") == state_id,
              "visual_capture_state_mismatch", "Capture protocol or UI state is not the expected one")
        sessions = [entry for entry in verification.get("install_sessions", []) if isinstance(entry, dict) and entry.get("id") == capture.get("installation_session_id")]
        _need(len(sessions) == 1, "visual_installation_missing", "Capture needs exactly one recorded installation session")
        session = sessions[0]
        _validate_install(session, manifest, verification, current_snapshot)
        _need(capture.get("target") == session["target"] and capture.get("bundle") == session["bundle"] and capture.get("hdc") == session["hdc"],
              "visual_capture_device_mismatch", "Capture device, bundle or hdc differs from installation")
        _need(capture.get("build_artifact_sha256") == verification.get("build", {}).get("artifact_sha256") and _same_snapshot(capture.get("source_snapshot"), current_snapshot),
              "visual_capture_stale", "Capture belongs to a different build or source snapshot")
        raw = _file(capture.get("image"), root)
        with _image(raw) as decoded:
            _need(capture.get("image_size") == list(decoded.size), "visual_capture_dimensions_mismatch", "Raw capture dimensions changed")
        hdc, target, bundle = session["hdc"]["path"], session["target"], session["bundle"]
        commands = capture.get("commands", {})
        foreground = [hdc, "-t", target, "shell", "aa", "dump", "-a"]
        for name in ("foreground_before", "foreground_after"):
            output = _command_output(commands.get(name), foreground, root)
            _need(_foreground_observed(output, bundle), "visual_foreground_unverified", "Capture log does not establish the expected foreground application")
        snapshot_output = _command_output(commands.get("snapshot"), [hdc, "-t", target, "shell", "snapshot_display"], root)
        remote = capture.get("remote_path")
        _need(isinstance(remote, str) and remote in re.findall(r"(/[^\s'\"]+\.(?:png|jpe?g))", snapshot_output, re.I),
              "visual_remote_capture_mismatch", "Received image was not the image reported by snapshot_display")
        _command_output(commands.get("recv"), [hdc, "-t", target, "file", "recv", remote, str(raw)], root)
        previous = _time(session["completed_at"])
        capture_started = _time(commands["foreground_before"]["started_at"])
        for other in verification.get("install_sessions", []):
            if isinstance(other, dict) and other.get("id") != session["id"] and other.get("target") == target:
                if previous < _time(other.get("completed_at")) <= capture_started:
                    raise ProvenanceError("visual_installation_superseded", "A newer installation session exists on the capture device")
        for name in ("foreground_before", "snapshot", "recv", "foreground_after"):
            _need(previous <= _time(commands[name]["started_at"]), "visual_capture_predates_install", "Capture commands must follow the recorded installation and run in order")
            previous = _time(commands[name]["completed_at"])
        _need(previous <= _time(capture["captured_at"]), "visual_timestamp_invalid", "Capture receipt precedes its commands")
        if provenance is not None:
            _need(hashlib.sha256(_transform(raw, provenance.get("operations"))).hexdigest() == image_record.get("sha256"),
                  "visual_transform_output_mismatch", "Derived image is not the exact controlled transform of its recorded raw frame")
        return []
    except (ProvenanceError, OSError, ValueError, TypeError, KeyError, ImportError) as exc:
        return [(getattr(exc, "code", "visual_provenance_invalid"), str(exc))]


def _rect(value, width, height):
    _need(isinstance(value, dict), "visual_component_geometry_invalid", "Component geometry must be an object")
    values = tuple(value.get(key) for key in ("x", "y", "width", "height"))
    _need(all(isinstance(n, int) and not isinstance(n, bool) for n in values), "visual_component_geometry_invalid", "Component geometry requires integer pixels")
    x, y, w, h = values
    _need(x >= 0 and y >= 0 and w > 0 and h > 0 and x + w <= width and y + h <= height,
          "visual_component_geometry_invalid", "Component geometry is outside the frame")
    return values


def _intersect(a, b):
    return max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])) * max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))


def _crop(image, rectangle):
    x, y, w, h = rectangle
    return image.crop((x, y, x + w, y + h)).convert("RGB")


def _energy(image):
    from PIL import ImageStat
    return sum(ImageStat.Stat(image.convert("RGB")).stddev) / (3 * 255)


def _edge_values(image):
    pixels = list(image.convert("L").getdata())
    width, height = image.size
    return [abs(pixels[y * width + x] - pixels[y * width + x - 1]) / 255 for y in range(height) for x in range(1, width)] + [abs(pixels[y * width + x] - pixels[(y - 1) * width + x]) / 255 for y in range(1, height) for x in range(width)]


def _component_contract(regions_state, ui_state, baseline):
    width, height = baseline.size
    viewport = regions_state.get("viewport", {})
    _need((viewport.get("width"), viewport.get("height")) == (width, height), "visual_component_viewport_mismatch", "Component contract viewport must equal the approved baseline")
    components = ui_state.get("components")
    _need(isinstance(components, list) and bool(components), "visual_components_missing", "The reviewed UI inventory must enumerate components and assertions")
    _need(all(isinstance(c, dict) and isinstance(c.get("id"), str) and c["id"] for c in components), "visual_components_invalid", "Components need unique IDs")
    component_map = {c["id"]: c for c in components}
    _need(len(component_map) == len(components), "visual_components_duplicate", "Component IDs must be unique")
    rois = regions_state.get("required_rois")
    _need(isinstance(rois, list) and bool(rois), "visual_components_missing", "Required component ROIs are missing")
    masks = [_rect(mask, width, height) for mask in regions_state.get("masks", [])]
    associations = {key: [] for key in component_map}
    rectangles = []
    for roi in rois:
        rect = _rect(roi, width, height)
        cid = roi.get("component_id")
        _need(cid in component_map, "visual_roi_component_unbound", "Each ROI must identify a reviewed component")
        _need(isinstance(roi.get("assertion_ids"), list) and bool(roi["assertion_ids"]), "visual_roi_assertions_missing", "Each ROI must identify the assertions it tests")
        _need(not any(_intersect(rect, mask) for mask in masks), "visual_component_masked", "Required component ROIs may not overlap masks")
        for other_cid, other in rectangles:
            intersection = _intersect(rect, other)
            union = rect[2] * rect[3] + other[2] * other[3] - intersection
            _need(other_cid == cid or intersection / union < 0.95, "visual_duplicate_component_roi", "Distinct components cannot claim identical or near-identical ROI geometry")
        rectangles.append((cid, rect))
        associations[cid].append((roi, rect))
    for cid, component in component_map.items():
        bounds = _rect(component.get("bounds"), width, height)
        _need(isinstance(component.get("source_locator"), str) and "#" in component["source_locator"], "visual_component_source_missing", "Component bounds need a reviewed source locator")
        assertions = component.get("assertions")
        _need(isinstance(assertions, list) and bool(assertions) and all(isinstance(a, dict) and isinstance(a.get("id"), str) and a["id"] for a in assertions),
              "visual_component_assertions_missing", "Each component needs explicit required assertions")
        expected = {a["id"] for a in assertions}
        _need(len(expected) == len(assertions), "visual_component_assertions_duplicate", "Assertion IDs must be unique within each component")
        covered = set()
        for roi, rect in associations[cid]:
            _need(set(roi["assertion_ids"]) <= expected, "visual_roi_assertions_unknown", "ROI names an assertion absent from the reviewed component")
            # Coverage in both directions prevents a tiny background strip and a
            # giant page rectangle from standing in for the actual component.
            intersection = _intersect(rect, bounds)
            _need(intersection / (bounds[2] * bounds[3]) >= COMPONENT_COVERAGE and intersection / (rect[2] * rect[3]) >= COMPONENT_COVERAGE,
                  "visual_component_coverage_insufficient", "ROI must cover the actual component, rather than a small background sample")
            covered.update(roi["assertion_ids"])
        if component.get("critical", True):
            _need(covered == expected, "visual_component_uncovered", "Every required assertion of a critical component needs an ROI")
            _need(_energy(_crop(baseline, bounds)) >= 0.01, "visual_component_background_only", "A critical component sample contains only a flat background; include its visible structure")
    return component_map, associations


def validate_components(regions_state, ui_state, baseline_path):
    try:
        with _image(baseline_path) as baseline:
            _component_contract(regions_state, ui_state, baseline)
        return []
    except (ProvenanceError, OSError, ValueError, TypeError, KeyError, ImportError) as exc:
        return [(getattr(exc, "code", "visual_component_invalid"), str(exc))]


def compare_components(regions_state, ui_state, baseline_path, capture_path):
    """Recompute pixel/edge assertions. Unsupported semantic assertions stay unresolved."""
    from PIL import ImageChops, ImageStat
    checks = []
    issues = validate_components(regions_state, ui_state, baseline_path)
    if issues:
        return {"status": "failed", "checks": [], "issues": issues, "limitations": VISUAL_LIMITATIONS}
    try:
        with _image(baseline_path) as baseline, _image(capture_path) as capture:
            _need(baseline.size == capture.size, "visual_component_viewport_mismatch", "Capture must use the controlled baseline viewport")
            components, _ = _component_contract(regions_state, ui_state, baseline)
            for component in components.values():
                if not component.get("critical", True):
                    continue
                bounds = _rect(component["bounds"], *baseline.size)
                expected, observed = _crop(baseline, bounds), _crop(capture, bounds)
                for assertion in component["assertions"]:
                    kind = assertion.get("kind")
                    check = {"component_id": component["id"], "assertion_id": assertion["id"], "kind": kind, "status": "unresolved"}
                    if kind == "pixel_match":
                        limit = assertion.get("maximum_normalized_mae", PIXEL_LIMIT)
                        _need(isinstance(limit, (int, float)) and not isinstance(limit, bool) and math.isfinite(limit) and 0 <= limit <= PIXEL_LIMIT,
                              "visual_component_threshold_invalid", "Pixel threshold cannot weaken the supported maximum")
                        score = sum(ImageStat.Stat(ImageChops.difference(expected, observed)).mean) / (3 * 255)
                        check.update(score=score, maximum=limit, status="passed" if score <= limit else "failed")
                    elif kind == "edge_match":
                        expected_edges, observed_edges = _edge_values(expected), _edge_values(observed)
                        denominator = sum(expected_edges)
                        _need(denominator > 0, "visual_component_background_only", "Structural comparison needs baseline edges")
                        score = sum(abs(a - b) for a, b in zip(expected_edges, observed_edges)) / denominator
                        limit = assertion.get("maximum_relative_edge_error", EDGE_LIMIT)
                        _need(isinstance(limit, (int, float)) and not isinstance(limit, bool) and math.isfinite(limit) and 0 <= limit <= EDGE_LIMIT,
                              "visual_component_threshold_invalid", "Edge threshold cannot weaken the supported maximum")
                        check.update(score=score, maximum=limit, status="passed" if score <= limit else "failed")
                    elif kind == "presence":
                        ratio = _energy(observed) / max(_energy(expected), 0.01)
                        check.update(score=ratio, minimum=0.5, status="passed" if ratio >= 0.5 else "failed")
                    else:
                        check["reason"] = "This semantic assertion has no implemented pixel verifier; independent evidence is required"
                    checks.append(check)
        status = "passed" if checks and all(c["status"] == "passed" for c in checks) else "unresolved" if checks and all(c["status"] != "failed" for c in checks) else "failed"
        return {"status": status, "checks": checks, "issues": [], "limitations": VISUAL_LIMITATIONS}
    except (ProvenanceError, OSError, ValueError, TypeError, KeyError, ImportError) as exc:
        return {"status": "failed", "checks": checks, "issues": [(getattr(exc, "code", "visual_component_invalid"), str(exc))], "limitations": VISUAL_LIMITATIONS}
