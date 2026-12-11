"""Reusable Harmony device observations. Candidate receipts never grant acceptance."""
from __future__ import annotations

import json
import re
import runpy
import subprocess
import time
from pathlib import Path

VERSION = 1
ACTIONS = {"observe", "tap", "text_tap", "back", "home", "launch", "swipe", "wait_for_text", "dismiss"}
SCREEN_OFF_TIMEOUT_MS = 2 * 60 * 60 * 1000


def resolved_observation(runtime, path, original):
    resolution = runtime.load(path.with_name(path.stem + '-resolution.json'))
    if not resolution or resolution.get('original_sha256') != runtime.file_hash(path):
        return original
    result = resolution.get('receipt', {})
    video = result.get('video', {})
    if result.get('context') != original.get('context') or result.get('operation_id') != original.get('operation_id'):
        return original
    if (result.get('status') == 'failed' and result.get('action_outcome') == 'command_confirmed_post_observation_missing' and
            original.get('status') == 'in_doubt' and original.get('effect') == 'navigation' and
            result.get('action') == original.get('action')):
        return result
    if (result.get('status') == 'failed' and original.get('record_type') == 'device_smoke' and
            original.get('action', {}).get('kind') == 'observe' and original.get('effect') == 'read_only' and
            original.get('status') == 'in_doubt' and original.get('video', {}).get('status') == 'awaiting_authorization' and
            video.get('status') == 'not_recorded' and video.get('authorization_expired') is True and not video.get('path')):
        return result
    if (result.get('status') == 'completed' and original.get('status') == 'completed' and
            original.get('record_type') == 'device_smoke' and original.get('video', {}).get('status') == 'failed' and
            original.get('video', {}).get('stop_confirmed') is True and video.get('status') == 'failed' and
            video.get('stop_confirmed') is True and video.get('empty_media') is True and not video.get('path')):
        return result
    if (result.get('status') != 'completed' or not video.get('path') or
            not Path(video['path']).is_file() or runtime.file_hash(video['path']) != video.get('sha256')):
        return original
    return result


def historical_resolution(runtime, run_dir, request, operation_id):
    """Read a settled historical step without binding it to the current build."""
    path = runtime.sidecar(run_dir, "device-step-" + runtime.digest(operation_id) + ".json")
    original = runtime.load(path)
    if not original:
        return None
    if (original.get("operation_id") != operation_id or
            original.get("request_sha256") != runtime.digest(request)):
        raise ValueError("Device operation ID reused with different request")
    settled = resolved_observation(runtime, path, original)
    if settled is original:
        return None
    return {"idempotent": True, "reconciled": True, "candidate_only": True, "receipt": settled}


def observation_summary(record):
    """Keep bulky UI trees in hash-bound files, not in every model tool result."""
    keys = ("status", "record_type", "candidate_only", "operation_id", "context", "device", "action", "error", "video", "installation_session_id", "build_artifact_sha256", "progress_fingerprint")
    result = {key: record[key] for key in keys if key in record}
    result["observations"] = [{key: row[key] for key in ("at", "process_id", "screenshot", "layout", "logs") if key in row}
                              for row in record.get("observations", [])[-3:]]
    return result


def reconcile_post_swipe_timeout(runtime, original):
    """Release only a confirmed swipe whose later layout timed out; never replay it."""
    action = original.get('action', {})
    if (original.get('status') != 'in_doubt' or original.get('record_type') != 'device_observation' or
            original.get('effect') != 'navigation' or
            action.get('kind') != 'swipe' or not original.get('action_dispatched') or
            original.get('recording_uncertain') or original.get('video') or
            not re.search(r'dumpLayout.*timed out', original.get('error', ''), re.I)):
        return None
    device = original.get('device', {})
    if not isinstance(device, dict) or not device.get('hdc') or not device.get('target'):
        return None
    expected = ['shell', 'uitest', 'uiInput', 'swipe', *map(str, action.get('points', []))]
    matches = [row for row in original.get('commands', []) if row.get('argv', [])[:3] ==
               [device['hdc'], '-t', device['target']] and row.get('argv', [])[-len(expected):] == expected]
    if len(matches) != 1 or matches[0].get('exit_code') != 0 or re.search(r'\[Fail\]|error:', matches[0].get('stdout', ''), re.I):
        return None
    captures = original.get('transient_captures', [])
    if not captures or not all(Path(row.get('path', '')).is_file() and
                               runtime.file_hash(row['path']) == row.get('sha256') for row in captures):
        return None
    return {**original, 'status': 'failed', 'action_outcome': 'command_confirmed_post_observation_missing',
            'error': 'Swipe command succeeded, but the post-action layout timed out. Action was not replayed; observe the current screen before judging its effect.',
            'recovered_at': time.time()}


def dismiss_target(check, nodes, hierarchy, bundle):
    matches = [n for n in nodes if n.get('hierarchy') == hierarchy]
    check(len(matches) == 1, 'Dismiss target must identify exactly one visible node')
    node = matches[0]
    check(node.get('bundleName') == bundle and node.get('enabled') in (True, 'true') and
          node.get('clickable') in (True, 'true'), 'Dismiss target must be enabled in the current App')
    bounds = [int(x) for x in re.findall(r'-?\d+', node.get('bounds', ''))]
    check(len(bounds) == 4 and 0 <= bounds[0] < bounds[2] <= 10000 and 0 <= bounds[1] < bounds[3] <= 10000,
          'Invalid dismissal bounds')
    return node, [(bounds[0] + bounds[2]) // 2, (bounds[1] + bounds[3]) // 2]


def prepare_screen_timeout(runtime, run_dir, manifest, device, operation_id, *, invoke=None):
    """Bounded, target-specific setup; failure is a warning, never a business gate."""
    invoke = subprocess.run if invoke is None else invoke
    if not isinstance(device, dict):
        raise ValueError("Device configuration must be an object")
    hdc, target = Path(device.get("hdc", "")), device.get("target")
    if not hdc.is_absolute() or not hdc.is_file() or not isinstance(target, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]+", target):
        raise ValueError("Screen timeout preparation requires an absolute hdc and explicit target")
    selected = manifest.get("application", {}).get("target")
    if selected and selected != target:
        raise ValueError("Screen timeout target differs from manifest.application.target")
    if not isinstance(operation_id, str) or not operation_id.strip():
        raise ValueError("Screen timeout preparation requires an operation ID")
    request = {"hdc": str(hdc), "target": target, "timeout_ms": SCREEN_OFF_TIMEOUT_MS}
    path = runtime.sidecar(run_dir, "screen-timeout-" + runtime.digest(operation_id) + ".json")
    previous = runtime.load(path)
    if previous:
        if previous.get("request") != request or previous.get("run_id") != manifest["run_id"]:
            raise ValueError("Screen timeout operation ID reused for a different device/run")
        return {"idempotent": True, "receipt": previous}
    record = {"run_id": manifest["run_id"], "operation_id": operation_id, "request": request,
              "status": "started", "commands": [], "started_at": time.time(), "changes_quality_gates": False}
    runtime.write_json(path, record)

    def run(argv):
        command = [str(hdc), "-t", target, "shell", *argv]
        row = {"argv": command}
        record["commands"].append(row)
        runtime.write_json(path, record)
        result = invoke(command, capture_output=True, text=True, timeout=5, check=False)
        row.update(exit_code=result.returncode, stdout=result.stdout, stderr=result.stderr)
        runtime.write_json(path, record)
        if result.returncode != 0:
            raise ValueError("Screen timeout command failed; inspect command output")
        return result.stdout

    def settings(output):
        match = re.search(
            r"^[ \t]*ScreenOffTime:[ \t]*Timeout=(-?\d+)ms"
            r"(?:[ \t]+OverrideTimeout=(-?\d+)ms)?[ \t]*\r?$", output, re.MULTILINE)
        if not match:
            raise ValueError("Screen timeout readback unavailable; preserve current settings")
        return {"timeout_ms": int(match[1]), "override_timeout_ms": int(match[2]) if match[2] is not None else -1}

    def effective(values):
        override = values["override_timeout_ms"]
        return override if override >= 0 else values["timeout_ms"]

    try:
        dump = ["hidumper", "-s", "PowerManagerService", "-a", "-s"]
        record["before"] = settings(run(dump))
        if effective(record["before"]) != SCREEN_OFF_TIMEOUT_MS:
            record["override_requested"] = True
            run(["power-shell", "timeout", "-o", str(SCREEN_OFF_TIMEOUT_MS)])
            record["after"] = settings(run(dump))
        else:
            record["after"] = record["before"]
        if effective(record["after"]) != SCREEN_OFF_TIMEOUT_MS:
            raise ValueError("Screen timeout override was not confirmed by device readback")
        record["status"] = "verified"
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        record.update(status="warning", error=str(exc),
                      next="Continue independent work; inspect device support and retry preparation with a new operation ID when conditions change")
    finally:
        record["finished_at"] = time.time()
        runtime.write_json(path, record)
    return {"idempotent": False, "receipt": record}


def execute(runtime, acceptance, run_dir, manifest, verification, current, state, request,
            operation_id, context, *, invoke=None, clock=time.monotonic, sleep=time.sleep, diagnostic=False):
    check = acceptance.require
    invoke = subprocess.run if invoke is None else invoke
    check(isinstance(request, dict), "Device step must be an object")
    key = runtime.digest(operation_id)
    receipt_path = runtime.sidecar(run_dir, ("device-smoke-" if diagnostic else "device-step-") + key + ".json")
    old = runtime.load(receipt_path)
    request_hash = runtime.digest(request)
    if old:
        check(old.get("request_sha256") == request_hash, "Device operation ID reused with different request")
        check(old.get("context") == context, "Historical device operation belongs to another source/package")
        resolved = resolved_observation(runtime, receipt_path, old)
        if resolved is not old:
            return {"idempotent": True, "receipt": resolved, "candidate_only": True}
        navigation_resolution = reconcile_post_swipe_timeout(runtime, old)
        if navigation_resolution:
            runtime.write_json(receipt_path.with_name(receipt_path.stem + '-resolution.json'),
                               {'original_sha256': runtime.file_hash(receipt_path), 'receipt': navigation_resolution})
            return {'idempotent': True, 'receipt': navigation_resolution, 'candidate_only': True, 'reconciled': True}
        expired_candidate = (diagnostic and old.get('record_type') == 'device_smoke' and
                             old.get('action', {}).get('kind') == 'observe' and old.get('effect') == 'read_only' and
                             old.get('video', {}).get('status') == 'awaiting_authorization')
        recoverable_failed = (diagnostic and old.get('record_type') == 'device_smoke' and
                              old.get('action', {}).get('kind') == 'observe' and old.get('effect') == 'read_only' and
                              old.get('status') == 'completed' and old.get('video', {}).get('status') == 'failed' and
                              old.get('video', {}).get('stop_confirmed') is True and
                              old.get('video', {}).get('backend') == 'huawei_service')
        if (old.get('status') == 'in_doubt' and (old.get('video', {}).get('stop_requested') or expired_candidate)) or recoverable_failed:
            recorder = runpy.run_path(str(Path(__file__).with_name('harness_recording.py')))
            commands = []
            def recover_command(argv):
                device = old['device']
                command = [device['hdc'], '-t', device['target'], *argv]
                result = invoke(command, capture_output=True, text=True, timeout=10, check=False)
                commands.append({'argv': command, 'stdout': result.stdout, 'stderr': result.stderr, 'exit_code': result.returncode})
                check(result.returncode == 0 and not re.search(r'\[Fail\]|error:', result.stdout, re.I), 'Recording recovery command failed')
                return result.stdout
            try:
                video = (recorder['reconcile_expired_authorization'](old['video'], recover_command) if expired_candidate else
                         recorder['recover_video'](runtime, old, runtime.sidecar(run_dir, 'device-' + key), recover_command))
            except ValueError as exc:
                if not recoverable_failed or 'empty media (0 bytes)' not in str(exc):
                    raise
                video = {**old['video'], 'status': 'failed', 'empty_media': True, 'reason': str(exc)}
            result = {**old, 'status': 'failed' if expired_candidate else 'completed', 'video': video,
                      'recording_uncertain': False, 'recovered_at': time.time()}
            if expired_candidate:
                result['error'] = video['reason']
            runtime.write_json(receipt_path.with_name(receipt_path.stem + '-resolution.json'),
                               {'original_sha256': runtime.file_hash(receipt_path), 'receipt': result, 'commands': commands})
            return {'idempotent': True, 'receipt': result, 'candidate_only': True, 'reconciled': True}
        check(old.get("status") in {"completed", "failed"}, "Device action is in doubt; inspect outcome, never replay")
        return {"idempotent": True, "receipt": old, "candidate_only": True}
    attempt = None
    if not diagnostic:
        check(state is not None and state["configured"] and not state["closed"], "Active acceptance configuration required")
        check(not state["run_budget_exhausted"], "Acceptance run time budget exhausted")
        issue = state["issues"].get(request.get("issue_id"), {})
        attempts = issue.get("attempts", [])
        check(bool(attempts), "Start a persistent acceptance attempt before device actions")
        attempt = attempts[-1]
        check(attempt["attempt_id"] == request.get("attempt_id") and "finished_at" not in attempt,
              "Device action requires the current unfinished attempt")
        check(issue["elapsed_seconds"] < state["policy"]["issue_seconds"], "Issue time budget exhausted")
    for gate in ("scope_approved", "ui_prototype_approved", "implemented", "wired", "build_passed"):
        check(current.gates.get(gate) is True, "Device execution requires current " + gate)
    blocked = current.recovery.get("continuation", {}).get("scenario_schedule", {}).get("blocked_scenarios", [])
    check(diagnostic or not any(row["scenario_id"] == request.get("issue_id") for row in blocked),
          "Scenario prerequisites are blocked; execute an independent ready scenario")
    action = request.get("action", {})
    check(isinstance(action, dict) and action.get("kind") in ACTIONS, "Unsupported reusable device action")
    if diagnostic:
        check(action["kind"] in {"launch", "observe", "dismiss"} and request.get("effect") == ("read_only" if action["kind"] == "observe" else "navigation"),
              "Only launch, observe and evidence-bound dismiss are supported for diagnostic smoke")
        check(not request.get("issue_id") and not request.get("attempt_id"), "Smoke cannot impersonate a scenario attempt")
    device = request.get("device", {})
    check(isinstance(device, dict), "Device configuration required")
    for field in ("target", "bundle", "ability"):
        check(isinstance(device.get(field), str) and re.fullmatch(r"[A-Za-z0-9_.:-]+", device[field]),
              "Explicit safe device identity required: " + field)
    hdc = Path(device.get("hdc", ""))
    check(hdc.is_absolute() and hdc.is_file(), "Absolute hdc executable required")
    bundle = device["bundle"]
    expected_bundle = manifest.get("application", {}).get("bundle_name")
    check(expected_bundle == bundle, "Device bundle differs from the recorded application")
    seconds = acceptance.number(request.get("timeout_seconds", 30), "timeout_seconds", 1)
    check(seconds <= 120, "Device step timeout must be <= 120 seconds")
    record_seconds = request.get("record_seconds", 0)
    check(type(record_seconds) is int and 0 <= record_seconds <= 30 and (record_seconds == 0 or record_seconds + 15 <= seconds),
          "Video recording must be 0..30 seconds with at least 15 seconds for capture")
    timeout_policy = request.get("screen_timeout_policy", "two_hours")
    check(timeout_policy in {"two_hours", "preserve"}, "Unknown screen timeout policy")
    burst_count = request.get("capture_count", 0)
    check(type(burst_count) is int and 0 <= burst_count <= 20, "Capture burst must be 0..20 frames")
    kind = action["kind"]
    read_only = kind in {"observe", "wait_for_text"}
    effect = request.get("effect")
    check(effect in ({"read_only"} if read_only else {"interaction", "navigation", "account_write", "publish", "delete", "paid"}), "Explicit action effect required")
    cost = acceptance.number(request.get("reserved_spend", 0), "reserved_spend")
    check((effect == "paid" and cost > 0) or (effect != "paid" and cost == 0), "Paid action requires a positive reservation")
    all_steps = [resolved_observation(runtime, path, runtime.load(path, {})) for pattern in ("device-step-*.json", "device-smoke-*.json") for path in receipt_path.parent.glob(pattern) if not path.name.endswith('-resolution.json')]
    check(not any(r.get("status") in {"started", "in_doubt"} and r.get("device", {}).get("target") == device["target"] for r in all_steps),
          "Reconcile the previous device action before another step")
    dismiss_node = None
    if kind == 'dismiss':
        check(diagnostic, 'Dismiss preparation belongs to diagnostic smoke, not a scenario assertion')
        check(acceptance.text(action.get('reason')), 'Explain the close control from the observed screenshot')
        source = next((r for r in all_steps if r.get('operation_id') == action.get('observation_operation_id')), None)
        check(source is not None and source.get('status') == 'completed' and source.get('context') == context and
              source.get('installation_session_id') == request.get('installation_session_id') and source.get('device') == device,
              'Dismiss requires a completed observation of the current device/package')
        check(0 <= time.time() - source.get('finished_at', 0) <= 180, 'Observation is stale; observe again before dismissal')
        check(not any(r.get('device', {}).get('target') == device['target'] and
                      r.get('started_at', 0) > source.get('finished_at', 0) for r in all_steps),
              'Device changed since observation; observe again')
        observation = source.get('observations', [])[-1]
        for field in ('screenshot', 'layout'):
            evidence = observation.get(field, {})
            check(Path(evidence.get('path', '')).is_file() and runtime.file_hash(evidence['path']) == evidence.get('sha256'),
                  'Dismiss observation evidence changed')
        dismiss_node, _ = dismiss_target(check, observation.get('nodes', []), action.get('hierarchy'), bundle)
    previous_steps = [r for r in all_steps if attempt and r.get("attempt_id") == attempt["attempt_id"]]
    check(not any(r.get("status") in {"started", "in_doubt"} for r in previous_steps),
          "Reconcile the previous device action before another step")
    prior_spend = sum(r.get("reserved_spend", 0) for r in previous_steps)
    check(prior_spend + cost <= (attempt["reserved_spend"] if attempt else 0), "Device steps exceed the attempt spending reservation")
    if kind in {"tap", "swipe"}:
        coords = action.get("points")
        check(isinstance(coords, list) and len(coords) == (2 if kind == "tap" else 4)
              and all(type(x) is int and 0 <= x <= 10000 for x in coords), "Invalid screen coordinates")
    if kind in {"text_tap", "wait_for_text"}:
        check(acceptance.text(action.get("text")), "Exact visible text required")
    log_tag = request.get("log_tag")
    check(log_tag is None or isinstance(log_tag, str) and re.fullmatch(r"[A-Za-z0-9_.:-]+", log_tag), "Invalid log tag")
    record = {"version": VERSION, "record_type": "device_smoke" if diagnostic else "device_observation", "candidate_only": True,
              "operation_id": operation_id, "request_sha256": request_hash, "context": context,
              "attempt_start_context": attempt["context"] if attempt else None,
              "issue_id": request.get("issue_id"), "attempt_id": attempt["attempt_id"] if attempt else None,
              "reserved_spend": cost, "status": "started", "started_at": time.time(),
              "authorization_id": request.get("authorization_id"), "account_ref": request.get("account_ref"),
              "currency": request.get("currency"), "effect": effect,
              "device": device, "action": action, "commands": [], "observations": [],
              "installation_session_id": request.get("installation_session_id"),
              "executor_sha256": runtime.file_hash(__file__),
              "build_artifact_sha256": verification.get("build", {}).get("artifact_sha256")}
    runtime.write_json(receipt_path, record)
    output = runtime.sidecar(run_dir, "device-" + key)
    output.mkdir(parents=True, exist_ok=False)
    if timeout_policy == "two_hours":
        record["device_preparation"] = prepare_screen_timeout(runtime, run_dir, manifest, device,
            "auto-screen-timeout:" + device["target"] + ":" + str(request.get("installation_session_id", "initial")), invoke=invoke)
        runtime.write_json(receipt_path, record)
    started = clock()

    def run(argv, cleanup=False):
        remaining = 5 if cleanup else seconds - (clock() - started)
        check(remaining > 0, "Device step timed out")
        command = [str(hdc), "-t", device["target"], *argv]
        if "uiInput" in argv or argv[:3] == ["shell", "aa", "start"]:
            record["action_dispatched"] = True
            runtime.write_json(receipt_path, record)
        result = invoke(command, capture_output=True, text=True, timeout=remaining, check=False)
        record["commands"].append({"argv": command, "exit_code": result.returncode,
                                   "stdout": result.stdout, "stderr": result.stderr, "at": time.time()})
        runtime.write_json(receipt_path, record)
        check(result.returncode == 0, "Device command failed; inspect recorded stdout/stderr")
        check(not re.search(r"\[Fail\]|error:|error opening file", result.stdout, re.I), "Device command reported an error; inspect recorded output")
        return result.stdout

    def capture(require_app=True):
        label = str(len(record["observations"]))
        remote = "/data/local/tmp/harness-" + key
        before_pid = run(["shell", "pidof", bundle]).strip() if require_app else None
        if require_app:
            check(re.fullmatch(r"[1-9][0-9]*", before_pid) is not None, "One running application process required")
        layout, picture = output / (label + ".json"), output / (label + ".jpeg")
        run(["shell", "snapshot_display", "-f", remote + ".jpeg"])
        run(["file", "recv", remote + ".jpeg", str(picture)])
        run(["shell", "uitest", "dumpLayout", "-p", remote + ".json"])
        run(["file", "recv", remote + ".json", str(layout)])
        if require_app:
            check(before_pid == run(["shell", "pidof", bundle]).strip(), "Application restarted during capture")
        nodes = []

        def walk(node, owner=None):
            attributes = dict(node.get("attributes", {}))
            owner = attributes.get('bundleName') or owner
            if owner:
                attributes['bundleName'] = owner
            if attributes.get("visible") in (True, "true"):
                nodes.append(attributes)
            for child in node.get("children", []):
                walk(child, owner)

        walk(json.loads(layout.read_text(encoding="utf-8")))
        if require_app:
            check(any(n.get("bundleName") == bundle for n in nodes), "Expected app is not visible")
        observation = {"at": time.time(), "process_id": before_pid, "nodes": nodes,
                       "layout": {"path": str(layout), "sha256": runtime.file_hash(layout)},
                       "screenshot": {"path": str(picture), "sha256": runtime.file_hash(picture)}}
        record["observations"].append(observation)
        if log_tag:
            log_text = run(["shell", "hilog", "-x", "-T", log_tag])
            check(len(log_text.encode("utf-8")) <= 12 * 1024 * 1024, "Device logs exceed observation read limit")
            log_file = output / (label + ".hilog.txt")
            log_file.write_text(log_text, encoding="utf-8")
            observation["logs"] = {"path": str(log_file), "sha256": runtime.file_hash(log_file), "tag": log_tag}
        runtime.write_json(receipt_path, record)
        return nodes

    try:
        nodes = capture(require_app=kind != "launch")
        if kind == 'dismiss':
            node, points = dismiss_target(check, nodes, action.get('hierarchy'), bundle)
            identity = ('hierarchy', 'bounds', 'type', 'text', 'description', 'bundleName', 'hashcode', 'hostWindowId')
            check(all(node.get(k) == dismiss_node.get(k) for k in identity), 'Dismiss target changed; inspect the new observation')
            check(not any(n.get('type') == 'root' and n.get('focused') in (True, 'true') and
                          n.get('bundleName') != bundle for n in nodes), 'Another window is focused; do not dismiss system dialogs')
            run(['shell', 'uitest', 'uiInput', 'click', *map(str, points)])
        elif kind == "text_tap":
            matches = [n for n in nodes if n.get("text") == action["text"] and n.get("bundleName", bundle) == bundle]
            check(len(matches) == 1, "Visible text must identify exactly one node")
            bounds = [int(x) for x in re.findall(r"-?\d+", matches[0].get("bounds", ""))]
            check(len(bounds) == 4 and 0 <= bounds[0] < bounds[2] and 0 <= bounds[1] < bounds[3], "Invalid node bounds")
            points = [(bounds[0] + bounds[2]) // 2, (bounds[1] + bounds[3]) // 2]
            run(["shell", "uitest", "uiInput", "click", *map(str, points)])
        elif kind in {"tap", "swipe"}:
            run(["shell", "uitest", "uiInput", "click" if kind == "tap" else "swipe", *map(str, action["points"])])
        elif kind in {"back", "home"}:
            run(["shell", "uitest", "uiInput", "keyEvent", kind.title()])
        elif kind == "launch":
            run(["shell", "aa", "start", "-a", device["ability"], "-b", bundle])
        elif kind == "wait_for_text":
            while not any(n.get("text") == action["text"] for n in nodes):
                check(clock() - started < seconds, "Visible text wait timed out")
                sleep(min(.5, max(0, seconds - (clock() - started))))
                nodes = capture()
        if not read_only:
            record["transient_captures"] = []
            for index in range(burst_count):
                remote = "/data/local/tmp/harness-burst-" + key + ".jpeg"
                picture = output / ("transient-" + str(index) + ".jpeg")
                run(["shell", "snapshot_display", "-f", remote])
                run(["file", "recv", remote, str(picture)])
                record["transient_captures"].append({"at": time.time(), "path": str(picture), "sha256": runtime.file_hash(picture)})
                runtime.write_json(receipt_path, record)
            if kind == "launch":
                while True:
                    nodes = capture(require_app=False)
                    if any(n.get("bundleName") == bundle for n in nodes):
                        break
                    check(clock() - started < seconds, "Application launch timed out")
                    sleep(min(.5, max(0, seconds - (clock() - started))))
            capture(require_app=kind not in {"home", "back"})
        if record_seconds:
            recorder = runpy.run_path(str(Path(__file__).with_name('harness_recording.py')))
            recorder['record_video'](runtime, record, output, key, record_seconds, run,
                                    lambda: runtime.write_json(receipt_path, record), sleep, clock)
            if record['video']['status'] == 'recorded':
                capture()
        record["status"] = "in_doubt" if record.get('recording_uncertain') else "completed"
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        record.update(status="in_doubt" if record.get("action_dispatched") else "failed", error=str(exc))
    finally:
        if record.get('observations'):
            record['progress_fingerprint'] = runtime.digest({
                'nodes': [{k: n.get(k) for k in ('type', 'text', 'description', 'bounds', 'bundleName', 'selected')}
                          for n in record['observations'][-1]['nodes']],
                'video_status': record.get('video', {}).get('status')})
        record.update(finished_at=time.time(), elapsed_seconds=clock() - started)
        runtime.write_json(receipt_path, record)
    return {"idempotent": False, "receipt": record, "candidate_only": True}


def android_reference(runtime, preflight, run_dir, manifest, request, operation_id,
                      *, invoke=None, clock=time.monotonic, source_snapshot=None):
    """Observe the connected source app before Harmony exists; not a Harmony test PASS."""
    from PIL import Image
    import xml.etree.ElementTree as ET

    check = preflight.require
    invoke = subprocess.run if invoke is None else invoke
    check(isinstance(request, dict), "Android reference request must be an object")
    if request.get("reconcile_operation_id"):
        original = runtime.load(runtime.sidecar(run_dir, "android-reference-" + runtime.digest(request["reconcile_operation_id"]) + ".json"))
        check(original is not None and original.get("run_id") == manifest["run_id"] and
              original.get("status") in {"started", "in_doubt"}, "Only unresolved Android operations can be reconciled")
        check(preflight.text(request.get("finding")), "Observed outcome required for reconciliation")
        preflight.file_record(request.get("evidence"), manifest["artifact_root"])
        path = runtime.sidecar(run_dir, "android-resolution-" + runtime.digest(request["reconcile_operation_id"]) + ".json")
        resolution = {"operation_id": operation_id, "request": request, "original_sha256": runtime.file_hash(
            runtime.sidecar(run_dir, "android-reference-" + runtime.digest(request["reconcile_operation_id"]) + ".json"))}
        prior = runtime.load(path)
        check(prior is None or prior == resolution, "Android reconciliation is immutable")
        runtime.write_json(path, resolution)
        return {"idempotent": prior is not None, "resolution": resolution, "candidate_only": True}
    check(all(preflight.text(request.get(k)) for k in ("question", "expected", "state_id", "account_state")),
          "Reference needs a concrete question, expected behavior, state and account condition")
    device, action = request.get("device", {}), request.get("action", {})
    check(isinstance(device, dict) and isinstance(action, dict), "Device/action objects required")
    for field in ("target", "package"):
        check(isinstance(device.get(field), str) and re.fullmatch(r"[A-Za-z0-9_.:-]+", device[field]),
              "Explicit Android serial and package required")
    adb = Path(device.get("adb", ""))
    check(adb.is_absolute() and adb.is_file(), "Absolute adb executable required")
    kind = action.get("kind")
    check(kind in {"observe", "tap", "swipe", "back", "launch"}, "Unsupported Android probe action")
    effect = request.get("effect")
    check(effect == "read_only" if kind == "observe" else effect in preflight.EFFECTS[1:], "Explicit effect required")
    seconds = request.get("timeout_seconds", 30)
    check(type(seconds) is int and 1 <= seconds <= 120, "Probe timeout must be 1..120 seconds")
    count = request.get("capture_count", 1)
    check(type(count) is int and 1 <= count <= 20, "Capture burst must be 1..20 frames")
    if kind in {"tap", "swipe"}:
        points = action.get("points")
        check(isinstance(points, list) and len(points) == (2 if kind == "tap" else 4) and
              all(type(x) is int and 0 <= x <= 10000 for x in points), "Invalid Android coordinates")
    if kind == "launch":
        check(isinstance(action.get("component"), str) and
              re.fullmatch(re.escape(device["package"]) + r"/[A-Za-z0-9_.$]+", action["component"]), "Explicit package/activity required")
    key = runtime.digest(operation_id)
    receipt_path = runtime.sidecar(run_dir, "android-reference-" + key + ".json")
    old = runtime.load(receipt_path)
    request_hash = runtime.digest(request)
    if old:
        check(old.get("request_sha256") == request_hash and old.get("run_id") == manifest["run_id"], "Android operation ID reused")
        check(old.get("status") in {"completed", "failed"}, "Probe action is in doubt; inspect outcome before further writes")
        return {"idempotent": True, "candidate_only": True, "receipt": old}
    parity = runtime.load(Path(run_dir) / "parity-matrix.json", {"scenarios": []})
    preflight.authorize_step(runtime, run_dir, manifest, parity, request)
    for path in receipt_path.parent.glob("android-reference-*.json"):
        prior = runtime.load(path, {})
        resolution = runtime.load(runtime.sidecar(run_dir, "android-resolution-" + runtime.digest(prior.get("operation_id")) + ".json"))
        reconciled = False
        if resolution and resolution.get("original_sha256") == runtime.file_hash(path):
            preflight.file_record(resolution["request"]["evidence"], manifest["artifact_root"])
            reconciled = True
        check(reconciled or effect in {"read_only", "navigation"} or prior.get("status") not in {"started", "in_doubt"},
              "Inspect unresolved Android action before another external write")
    output = runtime.sidecar(run_dir, "android-probe-" + key)
    output.mkdir(parents=True, exist_ok=False)
    record = {"version": 1, "record_type": "android_reference", "candidate_only": True,
              "run_id": manifest["run_id"], "operation_id": operation_id, "request_sha256": request_hash,
              "status": "started", "device": device, "action": action, "effect": effect,
              "question": request["question"], "expected": request["expected"], "state_id": request["state_id"],
              "account_state": request["account_state"], "account_ref": request.get("account_ref"),
              "authorization_id": request.get("authorization_id"), "currency": request.get("currency"),
              "reserved_spend": request.get("reserved_spend", 0), "source_snapshot": source_snapshot or manifest.get("android"),
              "source_build_equivalence": "unverified", "started_at": time.time(), "commands": [], "captures": []}
    runtime.write_json(receipt_path, record)
    started = clock()

    def run(argv, binary=False, dispatch=False):
        remaining = seconds - (clock() - started)
        check(remaining > 0, "Android probe timed out")
        if dispatch:
            record["action_dispatched"] = True
            runtime.write_json(receipt_path, record)
        command = [str(adb), "-s", device["target"], *argv]
        result = invoke(command, capture_output=True, timeout=remaining, check=False)
        stdout = result.stdout if isinstance(result.stdout, bytes) else result.stdout.encode()
        stderr = result.stderr.decode(errors="replace") if isinstance(result.stderr, bytes) else result.stderr
        record["commands"].append({"argv": command, "exit_code": result.returncode,
                                   "stdout": "<PNG bytes>" if binary else stdout.decode(errors="replace"),
                                   "stderr": stderr, "at": time.time()})
        runtime.write_json(receipt_path, record)
        check(result.returncode == 0, "Android command failed; inspect recorded output")
        return stdout if binary else stdout.decode(errors="replace")

    def snapshot(label):
        picture = output / (label + ".png")
        picture.write_bytes(run(["exec-out", "screencap", "-p"], binary=True))
        with Image.open(picture) as im:
            im.verify()
        row = {"at": time.time(), "screenshot": {"path": str(picture), "sha256": runtime.file_hash(picture)}}
        record["captures"].append(row)
        runtime.write_json(receipt_path, record)

    try:
        check(run(["get-state"]).strip() == "device", "Android device unavailable or unauthorized")
        info = run(["shell", "dumpsys", "package", device["package"]])
        check("versionCode=" in info, "Requested Android app is not installed")
        package = output / "package.txt"
        package.write_text(info, encoding="utf-8")
        record["package_identity"] = {"path": str(package), "sha256": runtime.file_hash(package)}
        record["display"] = run(["shell", "wm", "size"])
        record["foreground_before"] = run(["shell", "dumpsys", "activity", "activities"])
        if kind != "launch":
            check(any(device["package"] + "/" in line and
                      ("ResumedActivity" in line or "topResumedActivity" in line)
                      for line in record["foreground_before"].splitlines()), "Target Android app is not foreground")
        snapshot("before")
        if kind in {"tap", "swipe"}:
            run(["shell", "input", kind, *map(str, action["points"])], dispatch=True)
        elif kind == "back":
            run(["shell", "input", "keyevent", "4"], dispatch=True)
        elif kind == "launch":
            run(["shell", "am", "start", "-W", "-n", action["component"]], dispatch=True)
        # Capture transient UI immediately; package checks and hierarchy dumps stay outside the burst.
        for index in range(count):
            snapshot("after-" + str(index))
        remote = "/data/local/tmp/harness-" + key + ".xml"
        run(["shell", "uiautomator", "dump", remote])
        tree = output / "hierarchy.xml"
        tree.write_text(run(["shell", "cat", remote]), encoding="utf-8")
        ET.parse(tree)
        record["hierarchy"] = {"path": str(tree), "sha256": runtime.file_hash(tree)}
        record["foreground_after"] = run(["shell", "dumpsys", "activity", "activities"])
        record["status"] = "completed"
    except (ValueError, OSError, subprocess.SubprocessError, ET.ParseError) as exc:
        record.update(status="in_doubt" if record.get("action_dispatched") else "failed", error=str(exc))
    finally:
        record.update(finished_at=time.time(), elapsed_seconds=clock() - started)
        runtime.write_json(receipt_path, record)
    return {"idempotent": False, "candidate_only": True, "receipt": record,
            "next": "Compare the question against Harmony and source; record the finding with original captures"}
